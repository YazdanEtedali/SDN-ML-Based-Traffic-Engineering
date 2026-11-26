"""Phase 0 Ryu app: explicit two-path forwarding and selective flow migration.

Feasibility code only (Phase 0). Not the final Flow Registry or controller.

Use only with phase0/two_path_topo.py. The app never floods: the two parallel
s1-s2 links would form a loop. All forwarding comes from explicit per-path
rules, and every rule carries a cookie that identifies its flow and path:

    cookie = 0xB000 | (flow_id << 4) | path_id     e.g. 0xB012 = flow 1, path 2
    table-miss rule cookie = 0xB000

Rules are only ever removed selectively, by exact cookie (cookie_mask 0xFFFF).
The flow table is never flushed.

Migration modes:
  mbb  make-before-break:
         1. add new-path egress rules (both switches, both directions); barrier
         2. add new-path ingress rules at a HIGHER priority (atomic takeover); barrier
         3. wait grace period (packets in flight on the old path drain)
         4. delete old-path rules by cookie; barrier
  bbm  break-before-make (negative control):
         1. delete old-path rules by cookie; barrier
         2. wait bbm_gap_s (deliberate outage)
         3. add new-path rules; barrier

REST API (port given by --wsapi-port, default 8080):
  GET  /phase0/state
  POST /phase0/setup                     install all flows on path 1
  POST /phase0/migrate/<flow_id>         JSON {"to":2,"mode":"mbb","grace_s":0.5,"bbm_gap_s":0.1}
  POST /phase0/cleanup                   delete all flow rules by cookie (table-miss stays)

Run (no root needed):
  /home/yazdan/.local/bin/ryu-manager --ofp-listen-host 127.0.0.1 --ofp-tcp-listen-port 6653 \
      --wsapi-host 127.0.0.1 --wsapi-port 8080 \
      /home/yazdan/Downloads/mpls/phase0/path_migration_app.py
"""

import json
import time

from ryu.app.wsgi import ControllerBase, WSGIApplication, route
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (CONFIG_DISPATCHER, DEAD_DISPATCHER,
                                    MAIN_DISPATCHER, set_ev_cls)
from ryu.lib import hub
from ryu.ofproto import ofproto_v1_3
from webob import Response

APP_NAME = 'phase0_path_migration'

DPID_S1, DPID_S2 = 1, 2
PATH_PORTS = {1: 2, 2: 3}            # must match two_path_topo.PATH_PORTS
# flow_id: (ip_a, port of a on s1, ip_b, port of b on s2)
FLOWS = {
    1: ('10.0.0.1', 1, '10.0.0.2', 1),   # test flow   h1 <-> h2
    2: ('10.0.0.3', 4, '10.0.0.4', 4),   # unrelated   h3 <-> h4
}

COOKIE_BASE = 0xB000
COOKIE_MASK = 0xFFFF
TABLE_MISS_COOKIE = COOKIE_BASE
EGRESS_PRIORITY = 100
INGRESS_BASE_PRIORITY = 200
BARRIER_TIMEOUT_S = 2.0


def flow_cookie(flow_id, path_id):
    return COOKIE_BASE | (flow_id << 4) | path_id


class Phase0PathMigration(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {'wsgi': WSGIApplication}

    def __init__(self, *args, **kwargs):
        super(Phase0PathMigration, self).__init__(*args, **kwargs)
        self.datapaths = {}
        self.flow_path = {}       # flow_id -> current path id
        self.ingress_gen = {}     # flow_id -> priority offset of current ingress
        self.packet_in_count = 0
        self.errors = []
        self._barrier_waiters = {}
        self._lock = hub.BoundedSemaphore(1)   # one REST operation at a time
        kwargs['wsgi'].register(Phase0RestController, {APP_NAME: self})

    # ------------------------------------------------------------------ events
    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def _state_change(self, ev):
        dp = ev.datapath
        if ev.state == MAIN_DISPATCHER:
            self.datapaths[dp.id] = dp
            self.logger.info('SWITCH CONNECTED    dpid=%s', dp.id)
        elif ev.state == DEAD_DISPATCHER and dp.id is not None:
            self.datapaths.pop(dp.id, None)
            self.logger.info('SWITCH DISCONNECTED dpid=%s', dp.id)

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def _features(self, ev):
        dp = ev.msg.datapath
        parser, ofp = dp.ofproto_parser, dp.ofproto
        self.logger.info('SWITCH FEATURES     dpid=%s OF version=0x%02x',
                         dp.id, ofp.OFP_VERSION)
        # Table-miss: send to controller (counted, never flooded).
        self._flow_mod(dp, ofp.OFPFC_ADD, TABLE_MISS_COOKIE, 0, parser.OFPMatch(),
                       [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)])

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in(self, ev):
        # No flooding in a looped topology: unmatched packets are only counted.
        self.packet_in_count += 1

    @set_ev_cls(ofp_event.EventOFPBarrierReply, MAIN_DISPATCHER)
    def _barrier_reply(self, ev):
        waiter = self._barrier_waiters.get(ev.msg.xid)
        if waiter is not None:
            waiter.set()

    @set_ev_cls(ofp_event.EventOFPErrorMsg, [CONFIG_DISPATCHER, MAIN_DISPATCHER])
    def _error(self, ev):
        msg = ev.msg
        err = {'dpid': msg.datapath.id, 'type': msg.type, 'code': msg.code,
               'xid': msg.xid, 'time': time.time()}
        self.errors.append(err)
        self.logger.error('OFP ERROR %s', err)

    # ----------------------------------------------------------------- helpers
    def _flow_mod(self, dp, command, cookie, priority, match, actions=None):
        parser, ofp = dp.ofproto_parser, dp.ofproto
        inst = ([parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
                if actions is not None else [])
        delete = command in (ofp.OFPFC_DELETE, ofp.OFPFC_DELETE_STRICT)
        mod = parser.OFPFlowMod(
            datapath=dp, command=command, cookie=cookie,
            # For deletes, cookie_mask restricts the operation to this cookie.
            cookie_mask=COOKIE_MASK if delete else 0,
            table_id=ofp.OFPTT_ALL if delete else 0,
            priority=priority, match=match, instructions=inst,
            out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY)
        dp.send_msg(mod)

    def _barrier(self, dpids):
        """Send a barrier to each switch and wait for all replies."""
        t0 = time.time()
        waits = []
        for dpid in dpids:
            dp = self.datapaths[dpid]
            req = dp.ofproto_parser.OFPBarrierRequest(dp)
            dp.set_xid(req)
            ev = hub.Event()
            self._barrier_waiters[req.xid] = ev
            waits.append((dpid, req.xid, ev))
            dp.send_msg(req)
        ok = True
        for dpid, xid, ev in waits:
            remaining = max(0.0, BARRIER_TIMEOUT_S - (time.time() - t0))
            got = ev.wait(timeout=remaining)
            self._barrier_waiters.pop(xid, None)
            if not got:
                ok = False
                self.logger.error('BARRIER TIMEOUT dpid=%s', dpid)
        return ok, round((time.time() - t0) * 1000.0, 3)

    def _rules_for(self, flow_id, path_id):
        """Return [(dpid, kind, match_kwargs, out_port)] for one flow on one path."""
        ip_a, port_a, ip_b, port_b = FLOWS[flow_id]
        pp = PATH_PORTS[path_id]
        ip = dict(eth_type=0x0800)
        return [
            # a -> b
            (DPID_S1, 'ingress', dict(in_port=port_a, ipv4_src=ip_a, ipv4_dst=ip_b, **ip), pp),
            (DPID_S2, 'egress', dict(in_port=pp, ipv4_src=ip_a, ipv4_dst=ip_b, **ip), port_b),
            # b -> a
            (DPID_S2, 'ingress', dict(in_port=port_b, ipv4_src=ip_b, ipv4_dst=ip_a, **ip), pp),
            (DPID_S1, 'egress', dict(in_port=pp, ipv4_src=ip_b, ipv4_dst=ip_a, **ip), port_a),
        ]

    def _install(self, flow_id, path_id, kinds, gen):
        cookie = flow_cookie(flow_id, path_id)
        for dpid, kind, m, out in self._rules_for(flow_id, path_id):
            if kind not in kinds:
                continue
            dp = self.datapaths[dpid]
            parser, ofp = dp.ofproto_parser, dp.ofproto
            prio = EGRESS_PRIORITY if kind == 'egress' else INGRESS_BASE_PRIORITY + gen
            self._flow_mod(dp, ofp.OFPFC_ADD, cookie, prio, parser.OFPMatch(**m),
                           [parser.OFPActionOutput(out)])

    def _delete_cookie(self, cookie):
        for dpid in (DPID_S1, DPID_S2):
            dp = self.datapaths[dpid]
            self._flow_mod(dp, dp.ofproto.OFPFC_DELETE, cookie, 0,
                           dp.ofproto_parser.OFPMatch())

    def _require_switches(self):
        missing = [d for d in (DPID_S1, DPID_S2) if d not in self.datapaths]
        if missing:
            raise RuntimeError('switches not connected: %s' % missing)

    # -------------------------------------------------------------- operations
    def op_setup(self):
        self._require_switches()
        t0 = time.time()
        for fid in FLOWS:
            self.ingress_gen[fid] = 0
            self._install(fid, 1, ('egress',), 0)
        ok1, b1 = self._barrier((DPID_S1, DPID_S2))
        for fid in FLOWS:
            self._install(fid, 1, ('ingress',), 0)
            self.flow_path[fid] = 1
        ok2, b2 = self._barrier((DPID_S1, DPID_S2))
        self.logger.info('SETUP all flows on path 1 (barrier %s/%s ms)', b1, b2)
        return {'ok': ok1 and ok2, 't_start': t0, 't_end': time.time(),
                'flow_path': dict(self.flow_path)}

    def op_migrate(self, flow_id, to_path, mode='mbb', grace_s=0.5, bbm_gap_s=0.1):
        self._require_switches()
        if flow_id not in FLOWS or to_path not in PATH_PORTS:
            raise ValueError('unknown flow or path')
        old = self.flow_path[flow_id]
        if old == to_path:
            raise ValueError('flow %d already on path %d' % (flow_id, to_path))
        errors_before = len(self.errors)
        tl = {'flow_id': flow_id, 'from': old, 'to': to_path, 'mode': mode,
              'old_cookie': hex(flow_cookie(flow_id, old)),
              'new_cookie': hex(flow_cookie(flow_id, to_path))}
        tl['t_start'] = time.time()
        gen = self.ingress_gen[flow_id] + 1
        if mode == 'mbb':
            self._install(flow_id, to_path, ('egress',), gen)
            ok, tl['barrier_new_egress_ms'] = self._barrier((DPID_S1, DPID_S2))
            tl['t_new_egress_ready'] = time.time()
            self._install(flow_id, to_path, ('ingress',), gen)
            ok2, tl['barrier_switchover_ms'] = self._barrier((DPID_S1, DPID_S2))
            tl['t_switchover_acked'] = time.time()
            hub.sleep(grace_s)
            tl['grace_s'] = grace_s
            self._delete_cookie(flow_cookie(flow_id, old))
            ok3, tl['barrier_delete_old_ms'] = self._barrier((DPID_S1, DPID_S2))
            tl['t_old_deleted'] = time.time()
            tl['barriers_ok'] = ok and ok2 and ok3
        elif mode == 'bbm':
            self._delete_cookie(flow_cookie(flow_id, old))
            ok, tl['barrier_delete_old_ms'] = self._barrier((DPID_S1, DPID_S2))
            tl['t_old_deleted'] = time.time()
            hub.sleep(bbm_gap_s)
            tl['bbm_gap_s'] = bbm_gap_s
            self._install(flow_id, to_path, ('egress', 'ingress'), gen)
            ok2, tl['barrier_switchover_ms'] = self._barrier((DPID_S1, DPID_S2))
            tl['t_switchover_acked'] = time.time()
            tl['barriers_ok'] = ok and ok2
        else:
            raise ValueError('mode must be mbb or bbm')
        self.ingress_gen[flow_id] = gen
        self.flow_path[flow_id] = to_path
        tl['t_end'] = time.time()
        tl['duration_ms'] = round((tl['t_end'] - tl['t_start']) * 1000.0, 3)
        tl['ofp_errors'] = self.errors[errors_before:]
        self.logger.info('MIGRATE flow %d path %d -> %d (%s) in %.1f ms, barriers_ok=%s',
                         flow_id, old, to_path, mode, tl['duration_ms'], tl['barriers_ok'])
        return tl

    def op_cleanup(self):
        self._require_switches()
        cookies = []
        for fid in FLOWS:
            for pid in PATH_PORTS:
                c = flow_cookie(fid, pid)
                self._delete_cookie(c)
                cookies.append(hex(c))
        ok, b = self._barrier((DPID_S1, DPID_S2))
        self.flow_path.clear()
        self.logger.info('CLEANUP deleted cookies %s (barrier %s ms)', cookies, b)
        return {'ok': ok, 'deleted_cookies': cookies, 'barrier_ms': b}

    def state(self):
        return {'connected': sorted(self.datapaths), 'flow_path': self.flow_path,
                'ingress_gen': self.ingress_gen, 'packet_in_count': self.packet_in_count,
                'errors': self.errors}


class Phase0RestController(ControllerBase):
    def __init__(self, req, link, data, **config):
        super(Phase0RestController, self).__init__(req, link, data, **config)
        self.app = data[APP_NAME]

    def _run(self, fn, *args, **kwargs):
        with self.app._lock:
            try:
                body, status = fn(*args, **kwargs), 200
            except (RuntimeError, ValueError, KeyError) as e:
                body, status = {'error': str(e)}, 400
        return Response(status=status, content_type='application/json',
                        charset='utf-8', body=json.dumps(body))

    @route(APP_NAME, '/phase0/state', methods=['GET'])
    def get_state(self, req, **kwargs):
        return self._run(self.app.state)

    @route(APP_NAME, '/phase0/setup', methods=['POST'])
    def post_setup(self, req, **kwargs):
        return self._run(self.app.op_setup)

    @route(APP_NAME, '/phase0/migrate/{flow_id}', methods=['POST'])
    def post_migrate(self, req, flow_id, **kwargs):
        try:
            p = json.loads(req.body.decode() or '{}')
        except ValueError:
            p = {}
        return self._run(self.app.op_migrate, int(flow_id), int(p.get('to', 2)),
                         p.get('mode', 'mbb'), float(p.get('grace_s', 0.5)),
                         float(p.get('bbm_gap_s', 0.1)))

    @route(APP_NAME, '/phase0/cleanup', methods=['POST'])
    def post_cleanup(self, req, **kwargs):
        return self._run(self.app.op_cleanup)
