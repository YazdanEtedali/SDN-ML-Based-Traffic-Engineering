"""Phase 0 Ryu application: OpenFlow 1.3 L2 MAC-learning switch.

Feasibility code only. This is NOT the final research controller: there is no
Flow Registry, path selection, telemetry pipeline, ML, or migration logic here.

Run (no root needed; use the absolute path, because Ryu resolves a relative
path only against the current directory):
    /home/yazdan/.local/bin/ryu-manager --ofp-tcp-listen-port 6653 /home/yazdan/Downloads/mpls/phase0/l2_learning_app.py

Compatible with Python 3.8.10, Ryu 4.34, eventlet 0.31.1, OVS 2.13.8.
"""

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (CONFIG_DISPATCHER, DEAD_DISPATCHER,
                                    MAIN_DISPATCHER, set_ev_cls)
from ryu.lib.packet import ether_types, ethernet, packet
from ryu.ofproto import ofproto_v1_3

# All rules installed by this app carry this cookie, so they can be
# identified (and later selectively removed) with cookie matching, e.g.
#   ovs-ofctl -O OpenFlow13 dump-flows s1 cookie=0x0a/-1
PHASE0_COOKIE = 0x0A

TABLE_MISS_PRIORITY = 0
LEARNED_FLOW_PRIORITY = 10
# Learned entries expire after this many idle seconds, so stale MAC
# locations do not persist. Short enough to self-heal, long enough to inspect.
LEARNED_FLOW_IDLE_TIMEOUT = 60


class Phase0L2LearningSwitch(app_manager.RyuApp):
    # Only OpenFlow 1.3 is offered during version negotiation. A switch that
    # cannot speak 1.3 will fail the handshake instead of silently using 1.0.
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(Phase0L2LearningSwitch, self).__init__(*args, **kwargs)
        # {dpid: {mac: port_no}}
        self.mac_to_port = {}
        # {dpid: datapath}
        self.datapaths = {}

    # ------------------------------------------------------------------
    # Switch connection / disconnection
    # ------------------------------------------------------------------
    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def _state_change_handler(self, ev):
        datapath = ev.datapath
        dpid = datapath.id
        if ev.state == MAIN_DISPATCHER:
            if dpid not in self.datapaths:
                self.datapaths[dpid] = datapath
                self.logger.info('SWITCH CONNECTED    dpid=%s addr=%s',
                                 _fmt_dpid(dpid), datapath.address)
        elif ev.state == DEAD_DISPATCHER:
            if dpid is None:
                # Connection dropped before the handshake completed.
                self.logger.warning('SWITCH DISCONNECTED before handshake addr=%s',
                                    datapath.address)
                return
            self.datapaths.pop(dpid, None)
            # Forget learned locations: they may be invalid after reconnect.
            self.mac_to_port.pop(dpid, None)
            self.logger.info('SWITCH DISCONNECTED dpid=%s', _fmt_dpid(dpid))

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def _switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        self.logger.info('SWITCH FEATURES     dpid=%s OpenFlow version=0x%02x '
                         '(OF1.3=0x%02x) n_tables=%d',
                         _fmt_dpid(datapath.id), ofproto.OFP_VERSION,
                         ofproto_v1_3.OFP_VERSION, ev.msg.n_tables)

        # Table-miss: send the full packet to the controller (no buffering).
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER,
                                          ofproto.OFPCML_NO_BUFFER)]
        self._add_flow(datapath, TABLE_MISS_PRIORITY, match, actions)
        self.logger.info('FLOW-MOD table-miss dpid=%s -> CONTROLLER',
                         _fmt_dpid(datapath.id))

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def _port_status_handler(self, ev):
        msg = ev.msg
        ofproto = msg.datapath.ofproto
        reason = {ofproto.OFPPR_ADD: 'ADD',
                  ofproto.OFPPR_DELETE: 'DELETE',
                  ofproto.OFPPR_MODIFY: 'MODIFY'}.get(msg.reason, str(msg.reason))
        self.logger.info('PORT STATUS         dpid=%s port=%s name=%s reason=%s',
                         _fmt_dpid(msg.datapath.id), msg.desc.port_no,
                         msg.desc.name.decode(errors='replace')
                         if isinstance(msg.desc.name, bytes) else msg.desc.name,
                         reason)

    # ------------------------------------------------------------------
    # Packet-In: MAC learning and forwarding
    # ------------------------------------------------------------------
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        dpid = datapath.id
        in_port = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None:
            return
        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return  # no topology discovery in Phase 0

        src, dst = eth.src, eth.dst
        port_table = self.mac_to_port.setdefault(dpid, {})

        # Learn / relearn the source location.
        if port_table.get(src) != in_port:
            old = port_table.get(src)
            port_table[src] = in_port
            if old is None:
                self.logger.info('MAC LEARNED         dpid=%s mac=%s port=%s',
                                 _fmt_dpid(dpid), src, in_port)
            else:
                self.logger.info('MAC MOVED           dpid=%s mac=%s port %s -> %s',
                                 _fmt_dpid(dpid), src, old, in_port)

        out_port = port_table.get(dst, ofproto.OFPP_FLOOD)
        actions = [parser.OFPActionOutput(out_port)]

        if out_port != ofproto.OFPP_FLOOD:
            # Known destination: install a unicast rule so later packets of
            # this (in_port, src, dst) stay in the datapath.
            match = parser.OFPMatch(in_port=in_port, eth_src=src, eth_dst=dst)
            self._add_flow(datapath, LEARNED_FLOW_PRIORITY, match, actions,
                           idle_timeout=LEARNED_FLOW_IDLE_TIMEOUT)
            self.logger.info('FLOW-MOD            dpid=%s in_port=%s %s -> %s out_port=%s',
                             _fmt_dpid(dpid), in_port, src, dst, out_port)
        else:
            self.logger.debug('FLOOD               dpid=%s in_port=%s %s -> %s',
                              _fmt_dpid(dpid), in_port, src, dst)

        # Forward this packet. The table-miss rule uses OFPCML_NO_BUFFER, so
        # the full packet is always in msg.data; handle buffer_id anyway.
        data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id,
                                  in_port=in_port, actions=actions, data=data)
        datapath.send_msg(out)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _add_flow(self, datapath, priority, match, actions, idle_timeout=0,
                  hard_timeout=0):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(datapath=datapath, cookie=PHASE0_COOKIE,
                                priority=priority, match=match, instructions=inst,
                                idle_timeout=idle_timeout, hard_timeout=hard_timeout)
        datapath.send_msg(mod)


def _fmt_dpid(dpid):
    return '%016x' % dpid if dpid is not None else 'None'
