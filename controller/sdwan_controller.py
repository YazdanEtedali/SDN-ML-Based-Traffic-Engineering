"""SD-WAN topology controller (approved design rev. 3).

Scope: topology forwarding only. No telemetry pipeline, ML or Decision Engine.

Rules installed:
  every switch     table-miss -> controller (counted; unexpected traffic only)
                   IPv6 (eth_type 0x86dd) -> drop, counted (D6b; outside the IPv4-only experiment)
                   IPv4 mDNS (224.0.0.251 UDP 5353) -> drop, counted separately (D6b)
  transit uXa/uXb  static IPv4 in_port forwarding edge<->bottleneck; cross-traffic on uIa/uIb
  sA / sB          probe rules: UDP 7001/7002/7003 pinned to MPLS-/Internet-/LTE-like (both directions)
                   class rules (VoIP hAv<->hBv, Bulk hAb<->hBb) on the class's current underlay,
                   changed by make-before-break with barriers; old rules deleted by exact cookie

Cookie (64 bit): 0x5D | class(8) | underlay(8) | kind(8) | id(32)
  class: 0 none, 1 voip, 2 bulk, 3 probe, 4 cross ; underlay: 0 none, 1 M, 2 I, 3 L
  kind:  1 class ingress, 2 class egress, 3 transit, 4 noise drop, 5 table-miss, 6 probe

Telemetry (TELEMETRY_DESIGN.md): a hub thread sends OFPFlowStatsRequest + OFPPortStatsRequest
to every switch each SDWAN_STATS_INTERVAL seconds (env, default 1.0). Replies are stored RAW in a
bounded ring buffer (no processing in Ryu). Operational events go to a sequence-numbered log.
Class rules carry OFPFF_SEND_FLOW_REM so removal yields final counters.

REST (bind to localhost with --wsapi-host 127.0.0.1):
  GET  /telemetry/stats?since=<seq>    raw stats snapshots with seq > since (lock-free)
  GET  /telemetry/events?since=<seq>   operational events with seq > since (lock-free)
  POST /telemetry/config {"interval": s}  set the stats interval; <= 0 disables polling
  GET  /sdwan/state
  POST /sdwan/policy         {"class": "voip"|"bulk", "underlay": "M"|"I"|"L", "grace_s": 0.5}
  POST /sdwan/clear_policies

Run (no root):
  /home/yazdan/.local/bin/ryu-manager --ofp-listen-host 127.0.0.1 --ofp-tcp-listen-port 6653 \
      --wsapi-host 127.0.0.1 --wsapi-port 8080 /home/yazdan/Downloads/mpls/controller/sdwan_controller.py
"""

import collections
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'topology'))

from ryu.app.wsgi import ControllerBase, WSGIApplication, route  # noqa: E402
from ryu.base import app_manager  # noqa: E402
from ryu.controller import ofp_event  # noqa: E402
from ryu.controller.handler import (CONFIG_DISPATCHER, DEAD_DISPATCHER,  # noqa: E402
                                    MAIN_DISPATCHER, set_ev_cls)
from ryu.lib import hub  # noqa: E402
from ryu.lib.packet import ethernet, packet  # noqa: E402
from ryu.ofproto import ofproto_v1_3  # noqa: E402
from webob import Response  # noqa: E402

import underlays as U  # noqa: E402

APP = 'sdwan_controller'
TAG = 0x5D
CLASS_CODE = {'voip': 1, 'bulk': 2, 'probe': 3, 'cross': 4}
K_INGRESS, K_EGRESS, K_TRANSIT, K_NOISE, K_MISS, K_PROBE = 1, 2, 3, 4, 5, 6
P_MISS, P_NOISE_V6, P_NOISE_MDNS = 0, 1, 2
P_TRANSIT, P_CROSS = 10, 20
P_EGRESS, P_INGRESS_BASE, P_PROBE = 100, 200, 300
BARRIER_TIMEOUT_S = 2.0
STATS_INTERVAL_S = float(os.environ.get('SDWAN_STATS_INTERVAL', '1.0'))
# Desired policy persistence (survives Ryu restarts). Empty string disables persistence.
POLICY_FILE = os.environ.get('SDWAN_POLICY_FILE', os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'state', 'policy_state.json'))
SYNC_TIMEOUT_S = 2.0
RECONCILE_RETRIES = 3
CLASS_KINDS = (1, 2)      # K_INGRESS, K_EGRESS
STATS_RING = 1200          # ~75 s of snapshots for 8 switches x 2 kinds at 1 s
EVENT_RING = 5000
IPV4, IPV6 = 0x0800, 0x86dd
DPID_NAME = {v: k for k, v in U.DPIDS.items()}
KIND_NAME = {1: 'ingress', 2: 'egress', 3: 'transit', 4: 'noise', 5: 'table_miss', 6: 'probe'}


def cookie(cls=0, und=0, kind=0, ident=0):
    return (TAG << 56) | (cls << 48) | (und << 40) | (kind << 32) | ident


def ip_of(host):
    return U.HOSTS[host][0]


def port_of(host):
    return U.HOSTS[host][2]


class SdwanController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {'wsgi': WSGIApplication}

    def __init__(self, *args, **kwargs):
        super(SdwanController, self).__init__(*args, **kwargs)
        self.datapaths = {}
        self.policy = {}            # class -> underlay id ('M'/'I'/'L')
        self.gen = {}               # class -> ingress priority offset
        self.packet_in = {'total': 0, 'by_ethertype': {}, 'by_switch': {}}
        self.errors = []
        self.migrations = []
        self._waiters = {}
        self._lock = hub.BoundedSemaphore(1)
        # telemetry
        self.stats = collections.deque(maxlen=STATS_RING)
        self.tel_events = collections.deque(maxlen=EVENT_RING)
        self._stats_seq = 0
        self._event_seq = 0
        self._pending = {}          # xid -> partial multipart reply
        # policy reconciliation: desired (intent, persisted) vs applied (confirmed per edge switch)
        self.applied = {}           # switch -> {class: underlay}, set only after barrier + read-back
        self.reconcile_stats = {'runs': 0, 'installed': 0, 'removed': 0, 'failed': 0}
        self._sync = {}             # xid -> {'event', 'rows'} for synchronous flow dumps
        self._load_policy()
        self.stats_interval = STATS_INTERVAL_S
        kwargs['wsgi'].register(SdwanRest, {APP: self})
        self._poller = hub.spawn(self._poll_loop)

    # ---------------------------------------------------------------- telemetry
    def _event(self, etype, **fields):
        self._event_seq += 1
        e = {'seq': self._event_seq, 't': time.time(), 'type': etype}
        e.update(fields)
        self.tel_events.append(e)

    def _push_stats(self, entry):
        self._stats_seq += 1
        entry['seq'] = self._stats_seq
        self.stats.append(entry)

    def _poll_loop(self):
        """Send stats requests only; replies are handled asynchronously (non-blocking)."""
        while True:
            t_cycle = time.time()
            if self.stats_interval <= 0:          # polling disabled (overhead comparison)
                hub.sleep(0.5)
                continue
            # Requests not completed within 2 intervals are published as incomplete.
            for xid, p in list(self._pending.items()):
                if t_cycle - p['t_request'] > 2 * self.stats_interval:
                    self._pending.pop(xid, None)
                    p.update(t_reply=None, complete=False, reason='timeout')
                    self._push_stats(p)
            for dpid, dp in list(self.datapaths.items()):
                try:
                    parser, ofp = dp.ofproto_parser, dp.ofproto
                    for kind, req in (
                            ('flow', parser.OFPFlowStatsRequest(dp, 0, ofp.OFPTT_ALL, ofp.OFPP_ANY,
                                                                ofp.OFPG_ANY, 0, 0, parser.OFPMatch())),
                            ('port', parser.OFPPortStatsRequest(dp, 0, ofp.OFPP_ANY))):
                        dp.set_xid(req)
                        self._pending[req.xid] = {'kind': kind, 'switch': DPID_NAME.get(dpid, str(dpid)),
                                                  't_request': time.time(), 'body': []}
                        dp.send_msg(req)
                except Exception as e:  # never let telemetry kill the poller
                    self._event('telemetry_error', where='poll', switch=DPID_NAME.get(dpid), error=str(e))
            hub.sleep(max(0.05, self.stats_interval - (time.time() - t_cycle)))

    def _stats_reply(self, msg, rows):
        p = self._pending.get(msg.xid)
        if p is None:
            return
        p['body'].extend(rows)
        if not (msg.flags & msg.datapath.ofproto.OFPMPF_REPLY_MORE):
            self._pending.pop(msg.xid, None)
            p.update(t_reply=time.time(), complete=True)
            self._push_stats(p)

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def _flow_stats(self, ev):
        w = self._sync.get(ev.msg.xid)
        if w is not None:                       # synchronous dump requested by reconcile
            for s in ev.msg.body:
                outs = [a.port for i in s.instructions for a in getattr(i, 'actions', [])
                        if hasattr(a, 'port')]
                w['rows'].append({'cookie': s.cookie, 'priority': s.priority,
                                  'match': dict(s.match.items()), 'out': outs,
                                  'packets': s.packet_count})
            if not (ev.msg.flags & ev.msg.datapath.ofproto.OFPMPF_REPLY_MORE):
                w['event'].set()
            return
        rows = [{'cookie': s.cookie, 'priority': s.priority, 'table_id': s.table_id,
                 'packets': s.packet_count, 'bytes': s.byte_count,
                 'dur_s': s.duration_sec, 'dur_ns': s.duration_nsec,
                 'match': dict(s.match.items())} for s in ev.msg.body]
        self._stats_reply(ev.msg, rows)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats(self, ev):
        rows = [{'port_no': s.port_no, 'rx_packets': s.rx_packets, 'tx_packets': s.tx_packets,
                 'rx_bytes': s.rx_bytes, 'tx_bytes': s.tx_bytes, 'rx_dropped': s.rx_dropped,
                 'tx_dropped': s.tx_dropped, 'rx_errors': s.rx_errors, 'tx_errors': s.tx_errors,
                 'dur_s': s.duration_sec, 'dur_ns': s.duration_nsec} for s in ev.msg.body]
        self._stats_reply(ev.msg, rows)

    @set_ev_cls(ofp_event.EventOFPFlowRemoved, MAIN_DISPATCHER)
    def _flow_removed(self, ev):
        m = ev.msg
        self._event('flow_removed', switch=DPID_NAME.get(m.datapath.id), cookie=m.cookie,
                    priority=m.priority, reason=m.reason, packets=m.packet_count,
                    bytes=m.byte_count, dur_s=m.duration_sec, dur_ns=m.duration_nsec,
                    match=dict(m.match.items()))

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def _port_status(self, ev):
        m = ev.msg
        self._event('port_status', switch=DPID_NAME.get(m.datapath.id), port_no=m.desc.port_no,
                    reason=m.reason, state=m.desc.state)

    def telemetry_stats(self, since, limit=2000):
        items = [e for e in list(self.stats) if e['seq'] > since][:limit]
        oldest = self.stats[0]['seq'] if self.stats else None
        return {'interval_s': self.stats_interval, 'latest_seq': self._stats_seq,
                'oldest_seq': oldest, 'items': items}

    def telemetry_events(self, since, limit=5000):
        items = [e for e in list(self.tel_events) if e['seq'] > since][:limit]
        oldest = self.tel_events[0]["seq"] if self.tel_events else None
        return {'latest_seq': self._event_seq, 'oldest_seq': oldest, 'items': items}

    # ---------------------------------------------------------------- events
    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def _state(self, ev):
        dp = ev.datapath
        if ev.state == MAIN_DISPATCHER:
            self.datapaths[dp.id] = dp
            self._event('switch_connected', switch=DPID_NAME.get(dp.id, str(dp.id)))
            if dp.id in DPID_NAME:
                hub.spawn(self._reconcile_task, DPID_NAME[dp.id], dp)
            self.logger.info('SWITCH CONNECTED    %s (dpid 0x%x)', DPID_NAME.get(dp.id, '?'), dp.id)
        elif ev.state == DEAD_DISPATCHER and dp.id is not None:
            if self.datapaths.get(dp.id) is dp:
                self.datapaths.pop(dp.id, None)
            # Controller memory does not prove what the switch holds after a disconnect.
            self.applied.pop(DPID_NAME.get(dp.id), None)
            self._event('switch_disconnected', switch=DPID_NAME.get(dp.id, str(dp.id)))
            self.logger.info('SWITCH DISCONNECTED %s (dpid 0x%x)', DPID_NAME.get(dp.id, '?'), dp.id)

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def _features(self, ev):
        dp = ev.msg.datapath
        name = DPID_NAME.get(dp.id)
        if name is None:
            self.logger.error('Unknown dpid 0x%x: no rules installed', dp.id)
            return
        # Rules are NOT blindly (re-)installed here: re-adding identical rules resets their
        # counters. The reconcile task (spawned on MAIN state) installs only what is missing.
        self.logger.info('FEATURES            %s (reconcile follows)', name)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in(self, ev):
        # No flooding (the underlays form loops): Packet-Ins are only counted.
        msg = ev.msg
        eth = packet.Packet(msg.data).get_protocol(ethernet.ethernet)
        et = '0x%04x' % eth.ethertype if eth else 'unknown'
        sw = DPID_NAME.get(msg.datapath.id, str(msg.datapath.id))
        pi = self.packet_in
        pi['total'] += 1
        pi['by_ethertype'][et] = pi['by_ethertype'].get(et, 0) + 1
        pi['by_switch'][sw] = pi['by_switch'].get(sw, 0) + 1

    @set_ev_cls(ofp_event.EventOFPBarrierReply, MAIN_DISPATCHER)
    def _barrier_reply(self, ev):
        w = self._waiters.get(ev.msg.xid)
        if w is not None:
            w.set()

    @set_ev_cls(ofp_event.EventOFPErrorMsg, [CONFIG_DISPATCHER, MAIN_DISPATCHER])
    def _error(self, ev):
        m = ev.msg
        e = {'switch': DPID_NAME.get(m.datapath.id), 'type': m.type, 'code': m.code,
             'time': time.time()}
        self.errors.append(e)
        self._event('ofp_error', **{k: v for k, v in e.items() if k != 'time'})
        self.logger.error('OFP ERROR %s', e)

    # ---------------------------------------------------------------- helpers
    def _mod(self, dp, ck, prio, match, out_ports=None, command=None, flags=0):
        ofp, p = dp.ofproto, dp.ofproto_parser
        command = ofp.OFPFC_ADD if command is None else command
        delete = command in (ofp.OFPFC_DELETE, ofp.OFPFC_DELETE_STRICT)
        inst = []
        if out_ports is not None:
            # An empty action list means drop (still counted by the rule).
            inst = [p.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS,
                                            [p.OFPActionOutput(o) for o in out_ports])]
        dp.send_msg(p.OFPFlowMod(
            datapath=dp, command=command, cookie=ck,
            cookie_mask=0xFFFFFFFFFFFFFFFF if delete else 0,
            table_id=ofp.OFPTT_ALL if delete else 0, priority=prio, match=match,
            instructions=inst, out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY, flags=flags))

    def _barrier(self, names):
        t0 = time.time()
        waits = []
        for n in names:
            dp = self.datapaths[U.DPIDS[n]]
            req = dp.ofproto_parser.OFPBarrierRequest(dp)
            dp.set_xid(req)
            ev = hub.Event()
            self._waiters[req.xid] = ev
            waits.append((req.xid, ev))
            dp.send_msg(req)
        ok = True
        for xid, ev in waits:
            ok = ev.wait(timeout=max(0.0, BARRIER_TIMEOUT_S - (time.time() - t0))) and ok
            self._waiters.pop(xid, None)
        return bool(ok), round((time.time() - t0) * 1000, 3)

    # ---------------------------------------------------------------- rule specifications
    def _base_specs(self, name):
        """Base rules of a switch: [(cookie, priority, match_kwargs, out_ports, flags)]."""
        sp = [(cookie(kind=K_MISS), P_MISS, {}, ['CONTROLLER'], 0),
              (cookie(kind=K_NOISE, ident=1), P_NOISE_V6, {'eth_type': IPV6}, [], 0),
              (cookie(kind=K_NOISE, ident=2), P_NOISE_MDNS,
               {'eth_type': IPV4, 'ip_proto': 17, 'ipv4_dst': '224.0.0.251', 'udp_dst': 5353}, [], 0)]
        if name.startswith('u'):
            u = name[1]
            uc = U.UNDERLAYS[u]['code']
            E, B, X = U.TRANSIT_EDGE_PORT, U.TRANSIT_BOTTLENECK_PORT, U.TRANSIT_CROSS_PORT
            tk = cookie(und=uc, kind=K_TRANSIT)
            sp += [(tk, P_TRANSIT, {'in_port': E, 'eth_type': IPV4}, [B], 0),
                   (tk, P_TRANSIT, {'in_port': B, 'eth_type': IPV4}, [E], 0)]
            if u == 'I':
                ck = cookie(cls=CLASS_CODE['cross'], und=uc, kind=K_TRANSIT)
                me, peer = ('xIa', 'xIb') if name.endswith('a') else ('xIb', 'xIa')
                # Cross-traffic may only travel between the two cross hosts.
                sp += [(ck, P_CROSS, {'in_port': X, 'eth_type': IPV4, 'ipv4_src': ip_of(me),
                                      'ipv4_dst': ip_of(peer)}, [B], 0),
                       (ck, P_CROSS, {'in_port': B, 'eth_type': IPV4, 'ipv4_dst': ip_of(me)}, [X], 0)]
        else:
            a, b = 'hAp', 'hBp'
            for u, udp in U.PROBE_PORTS.items():
                up = U.EDGE_UNDERLAY_PORT[u]
                ck = cookie(cls=CLASS_CODE['probe'], und=U.UNDERLAYS[u]['code'], kind=K_PROBE)
                if name == 'sA':
                    sp += [(ck, P_PROBE, {'in_port': port_of(a), 'eth_type': IPV4, 'ip_proto': 17,
                                          'ipv4_src': ip_of(a), 'ipv4_dst': ip_of(b), 'udp_dst': udp}, [up], 0),
                           (ck, P_PROBE, {'in_port': up, 'eth_type': IPV4, 'ip_proto': 17,
                                          'ipv4_dst': ip_of(a), 'udp_src': udp}, [port_of(a)], 0)]
                else:
                    sp += [(ck, P_PROBE, {'in_port': up, 'eth_type': IPV4, 'ip_proto': 17,
                                          'ipv4_dst': ip_of(b), 'udp_dst': udp}, [port_of(b)], 0),
                           (ck, P_PROBE, {'in_port': port_of(b), 'eth_type': IPV4, 'ip_proto': 17,
                                          'ipv4_src': ip_of(b), 'ipv4_dst': ip_of(a), 'udp_src': udp}, [up], 0)]
        return sp

    def _class_specs(self, sw, cls, u, gen, kinds=('egress', 'ingress')):
        """Class-policy rules of one class on one edge switch."""
        a, b = U.CLASS_HOSTS[cls]
        src, dst = (a, b) if sw == 'sA' else (b, a)
        host_port = port_of(src)
        up = U.EDGE_UNDERLAY_PORT[u]
        ck = cookie(cls=CLASS_CODE[cls], und=U.UNDERLAYS[u]['code'])
        rem = 1        # OFPFF_SEND_FLOW_REM
        sp = []
        if 'egress' in kinds:
            sp.append((ck | (K_EGRESS << 32), P_EGRESS, {'in_port': up, 'eth_type': IPV4,
                       'ipv4_src': ip_of(dst), 'ipv4_dst': ip_of(src)}, [host_port], rem))
        if 'ingress' in kinds:
            sp.append((ck | (K_INGRESS << 32), P_INGRESS_BASE + gen, {'in_port': host_port,
                       'eth_type': IPV4, 'ipv4_src': ip_of(src), 'ipv4_dst': ip_of(dst)}, [up], rem))
        return sp

    def _install_spec(self, dp, spec):
        ck, prio, mkw, outs, flags = spec
        outs = [dp.ofproto.OFPP_CONTROLLER if o == 'CONTROLLER' else o for o in outs]
        self._mod(dp, ck, prio, dp.ofproto_parser.OFPMatch(**mkw), outs, flags=flags)

    def _spec_key(self, dp, spec):
        ck, prio, mkw, outs, _ = spec
        m = dict(dp.ofproto_parser.OFPMatch(**mkw).items())
        outs = [dp.ofproto.OFPP_CONTROLLER if o == 'CONTROLLER' else o for o in outs]
        return (ck, prio, tuple(sorted(m.items()))), outs

    def _class_rules(self, cls, u, kinds, gen):
        for sw in ('sA', 'sB'):
            dp = self.datapaths[U.DPIDS[sw]]
            for spec in self._class_specs(sw, cls, u, gen, kinds):
                self._install_spec(dp, spec)

    def _delete_class(self, cls, u):
        base = cookie(cls=CLASS_CODE[cls], und=U.UNDERLAYS[u]['code'])
        for sw in ('sA', 'sB'):
            dp = self.datapaths[U.DPIDS[sw]]
            for k in (K_INGRESS, K_EGRESS):
                self._mod(dp, base | (k << 32), 0, dp.ofproto_parser.OFPMatch(),
                          command=dp.ofproto.OFPFC_DELETE)

    def _require(self, names=None):
        names = names or list(U.DPIDS)
        missing = [n for n in names if U.DPIDS[n] not in self.datapaths]
        if missing:
            raise RuntimeError('switches not connected: %s' % missing)

    # ---------------------------------------------------------------- desired-policy persistence
    def _load_policy(self):
        self.policy_file_status = 'disabled'
        if not POLICY_FILE:
            return
        try:
            with open(POLICY_FILE) as f:
                st = json.load(f)
            self.policy = {k: v for k, v in st.get('desired', {}).items() if v in U.UNDERLAYS}
            self.gen = {k: int(v) for k, v in st.get('gen', {}).items()}
            self.policy_file_status = 'loaded'
        except (OSError, ValueError):
            self.policy_file_status = 'absent'

    def _save_policy(self):
        if not POLICY_FILE:
            return
        os.makedirs(os.path.dirname(POLICY_FILE), exist_ok=True)
        tmp = POLICY_FILE + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({'desired': self.policy, 'gen': self.gen, 't': time.time()}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, POLICY_FILE)

    # ---------------------------------------------------------------- reconciliation
    def _dump_managed(self, dp):
        """Synchronously read all 0x5D-tagged rules of a switch (None on timeout)."""
        p, ofp = dp.ofproto_parser, dp.ofproto
        req = p.OFPFlowStatsRequest(dp, 0, ofp.OFPTT_ALL, ofp.OFPP_ANY, ofp.OFPG_ANY,
                                    TAG << 56, 0xFF << 56, p.OFPMatch())
        dp.set_xid(req)
        w = {'event': hub.Event(), 'rows': []}
        self._sync[req.xid] = w
        dp.send_msg(req)
        got = w['event'].wait(timeout=SYNC_TIMEOUT_S)
        self._sync.pop(req.xid, None)
        return w['rows'] if got else None

    def _expected_specs(self, name):
        sp = self._base_specs(name)
        if name in ('sA', 'sB'):
            for cls, u in sorted(self.policy.items()):
                sp += self._class_specs(name, cls, u, self.gen.get(cls, 0))
        return sp

    def _diff(self, dp, name, rows):
        exp = {}
        for spec in self._expected_specs(name):
            k, outs = self._spec_key(dp, spec)
            exp[k] = (spec, outs)
        act = {}
        for r in rows:
            k = (r['cookie'], r['priority'], tuple(sorted(r['match'].items())))
            act[k] = r
        missing = [exp[k][0] for k in exp if k not in act or act[k]['out'] != exp[k][1]]
        wrong_out = [act[k] for k in exp if k in act and act[k]['out'] != exp[k][1]]
        # Stale = managed CLASS rules that the desired policy does not contain (wrong underlay,
        # old generation priority, duplicates). Base and unrelated rules are never deleted here.
        stale = [r for k, r in act.items() if k not in exp and ((r['cookie'] >> 32) & 0xFF) in CLASS_KINDS]
        return missing, stale + wrong_out

    def _reconcile(self, name):
        """Make the switch's managed rules equal the desired state. Caller holds self._lock."""
        dpid = U.DPIDS[name]
        dp = self.datapaths.get(dpid)
        r = {'switch': name, 't_start': time.time(), 'desired': dict(self.policy) if name in ('sA', 'sB') else None}
        if dp is None:
            r.update(ok=False, reason='not_connected')
            return r
        rows = self._dump_managed(dp)
        if rows is None:
            r.update(ok=False, reason='dump_timeout')
            return r
        missing, stale = self._diff(dp, name, rows)
        # install order: egress / base first, ingress last (never steer into a missing egress)
        order = sorted(missing, key=lambda sp: 1 if ((sp[0] >> 32) & 0xFF) == K_INGRESS else 0)
        for sp in order:
            self._install_spec(dp, sp)
        ok1, b1 = self._barrier((name,))
        for row in stale:
            self._mod(dp, row['cookie'], row['priority'], dp.ofproto_parser.OFPMatch(**row['match']),
                      command=dp.ofproto.OFPFC_DELETE_STRICT)
        ok2, b2 = self._barrier((name,)) if stale else (True, 0.0)
        rows2 = self._dump_managed(dp)            # read-back verification
        m2, s2 = self._diff(dp, name, rows2) if rows2 is not None else (['?'], ['?'])
        verified = ok1 and ok2 and rows2 is not None and not m2 and not s2
        if name in ('sA', 'sB'):
            if verified:
                self.applied[name] = dict(self.policy)
            else:
                self.applied.pop(name, None)
        self.reconcile_stats['runs'] += 1
        self.reconcile_stats['installed'] += len(missing)
        self.reconcile_stats['removed'] += len(stale)
        if not verified:
            self.reconcile_stats['failed'] += 1
        r.update(ok=verified, installed=len(missing), removed=len(stale), rules_before=len(rows),
                 rules_after=len(rows2) if rows2 is not None else None,
                 installed_kinds=sorted({KIND_NAME.get((sp[0] >> 32) & 0xFF, '?') for sp in missing}),
                 barrier_ms=[b1, b2], t_end=time.time())
        r['duration_ms'] = round((r['t_end'] - r['t_start']) * 1000, 3)
        self._event('reconcile_result', **{k: v for k, v in r.items() if k != 'switch'}, switch=name)
        self.logger.info('RECONCILE %s: installed %d, removed %d, verified %s (%.1f ms)',
                         name, len(missing), len(stale), verified, r['duration_ms'])
        return r

    def _reconcile_task(self, name, dp):
        hub.sleep(0.2)                            # let the switch reach steady MAIN state
        for attempt in range(RECONCILE_RETRIES):
            if self.datapaths.get(U.DPIDS[name]) is not dp:
                return                            # superseded by a newer connection
            with self._lock:
                r = self._reconcile(name)
            if r.get('ok'):
                return
            hub.sleep(1.0 + attempt)
        self._event('reconcile_failed', switch=name)

    def op_reconcile(self, switches=None):
        switches = switches or [n for n, d in U.DPIDS.items() if d in self.datapaths]
        return [self._reconcile(n) for n in switches]

    # ---------------------------------------------------------------- operations
    def op_policy(self, cls, u, grace_s=0.5):
        # Make-before-break spans both edges: refuse while an edge switch is disconnected.
        self._require(('sA', 'sB'))
        if cls not in U.CLASS_HOSTS or u not in U.UNDERLAYS:
            raise ValueError('unknown class or underlay')
        old = self.policy.get(cls)
        if old == u:
            # Idempotent: memory does not prove installation, so reconcile both edges.
            rec = [self._reconcile(n) for n in ('sA', 'sB')]
            return {'class': cls, 'underlay': u, 'changed': False, 'reconcile': rec,
                    'applied': all(x.get('ok') for x in rec)}
        errs = len(self.errors)
        gen = self.gen.get(cls, -1) + 1
        r = {'class': cls, 'from': old, 'to': u, 't_start': time.time()}
        self.policy[cls], self.gen[cls] = u, gen          # desired (intent) first, persisted
        self._save_policy()
        for n in ('sA', 'sB'):
            self.applied.get(n, {}).pop(cls, None)        # unconfirmed until verified below
        self._class_rules(cls, u, ('egress',), gen)
        ok1, r['barrier_egress_ms'] = self._barrier(('sA', 'sB'))
        self._class_rules(cls, u, ('ingress',), gen)
        ok2, r['barrier_switchover_ms'] = self._barrier(('sA', 'sB'))
        ok3 = True
        if old is not None:
            hub.sleep(grace_s)
            self._delete_class(cls, old)
            ok3, r['barrier_delete_ms'] = self._barrier(('sA', 'sB'))
        rec = [self._reconcile(n) for n in ('sA', 'sB')]  # read-back confirmation (+ stale cleanup)
        r.update(t_end=time.time(), barriers_ok=ok1 and ok2 and ok3,
                 ofp_errors=self.errors[errs:], changed=True,
                 applied=all(x.get('ok') for x in rec))
        r['duration_ms'] = round((r['t_end'] - r['t_start']) * 1000, 3)
        self.migrations.append(r)
        self._event('policy_change', **{k: v for k, v in r.items() if k != 'ofp_errors'})
        self.logger.info('POLICY %s: %s -> %s (%.1f ms, barriers_ok=%s, applied=%s)',
                         cls, old, u, r['duration_ms'], r['barriers_ok'], r['applied'])
        return r

    def op_clear_policies(self):
        self._require(('sA', 'sB'))
        for cls in U.CLASS_HOSTS:
            for u in U.UNDERLAYS:
                self._delete_class(cls, u)
        ok, ms = self._barrier(('sA', 'sB'))
        self.policy.clear()
        self.gen.clear()
        self._save_policy()
        rec = [self._reconcile(n) for n in ('sA', 'sB')]
        self._event('policies_cleared', barrier_ms=ms, verified=all(x.get('ok') for x in rec))
        self.logger.info('CLEARED class policies (barrier %s ms)', ms)
        return {'ok': ok and all(x.get('ok') for x in rec), 'barrier_ms': ms}

    def state(self):
        return {'connected': sorted(DPID_NAME.get(d, str(d)) for d in self.datapaths),
                'policy': self.policy, 'packet_in': self.packet_in,
                'errors': self.errors, 'migrations': len(self.migrations),
                'desired': dict(self.policy), 'gen': dict(self.gen),
                'applied': {k: dict(v) for k, v in self.applied.items()},
                'policy_consistent': all(self.applied.get(n) == self.policy for n in ('sA', 'sB')),
                'reconcile': dict(self.reconcile_stats), 'policy_file': self.policy_file_status,
                'stats_interval_s': self.stats_interval, 'stats_seq': self._stats_seq,
                'event_seq': self._event_seq, 't': time.time()}


class SdwanRest(ControllerBase):
    def __init__(self, req, link, data, **config):
        super(SdwanRest, self).__init__(req, link, data, **config)
        self.app = data[APP]

    def _run(self, fn, *a):
        with self.app._lock:
            try:
                body, status = fn(*a), 200
            except (RuntimeError, ValueError, KeyError) as e:
                body, status = {'error': str(e)}, 400
        return Response(status=status, content_type='application/json', charset='utf-8',
                        body=json.dumps(body))

    @route(APP, '/sdwan/state', methods=['GET'])
    def get_state(self, req, **kw):
        return self._json(self.app.state())     # lock-free read (telemetry polls it every interval)

    @route(APP, '/sdwan/policy', methods=['POST'])
    def post_policy(self, req, **kw):
        try:
            p = json.loads(req.body.decode() or '{}')
        except ValueError:
            p = {}
        return self._run(self.app.op_policy, p.get('class'), p.get('underlay'),
                         float(p.get('grace_s', 0.5)))

    @staticmethod
    def _json(body):
        return Response(status=200, content_type='application/json', charset='utf-8',
                        body=json.dumps(body))

    # Lock-free reads: must not wait behind a policy change holding the lock.
    @route(APP, '/telemetry/stats', methods=['GET'])
    def get_stats(self, req, **kw):
        return self._json(self.app.telemetry_stats(int(req.GET.get('since', 0)),
                                                   int(req.GET.get('limit', 2000))))

    @route(APP, '/telemetry/events', methods=['GET'])
    def get_events(self, req, **kw):
        return self._json(self.app.telemetry_events(int(req.GET.get('since', 0)),
                                                    int(req.GET.get('limit', 5000))))

    @route(APP, '/telemetry/config', methods=['POST'])
    def post_tconfig(self, req, **kw):
        try:
            p = json.loads(req.body.decode() or '{}')
            self.app.stats_interval = float(p['interval'])
        except (ValueError, KeyError) as e:
            return Response(status=400, body=str(e))
        self.app._event('telemetry_config', interval_s=self.app.stats_interval)
        return self._json({'interval_s': self.app.stats_interval})

    @route(APP, '/sdwan/reconcile', methods=['POST'])
    def post_reconcile(self, req, **kw):
        return self._run(self.app.op_reconcile)

    @route(APP, '/sdwan/clear_policies', methods=['POST'])
    def post_clear(self, req, **kw):
        return self._run(self.app.op_clear_policies)
