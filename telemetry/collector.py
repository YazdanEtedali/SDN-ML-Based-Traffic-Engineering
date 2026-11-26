#!/usr/bin/python3
"""Telemetry collector (TELEMETRY_DESIGN.md). No root needed. One process.

  python3 -B telemetry/collector.py --run-dir results/telemetry/<run_id> [--interval 1.0] [--gt]

Each cycle: Ryu state, Ryu stats/events since the last sequence number, new probe windows,
system overhead, (optional) ground truth. Writes raw/ and normalized/ JSONL and an atomic
checkpoint (state.json) so a restart resumes without loss inside Ryu's ring-buffer retention.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'topology'))
import underlays as U  # noqa: E402
from counters import counter_delta, expired_keys, flow_key  # noqa: E402
from rotation import Compressor, Manifest, RotatingJsonl, recover  # noqa: E402
from storage_monitor import CRITICAL, InsufficientStorage, StorageMonitor  # noqa: E402
from schema import (SCHEMA_VERSION, decode_cookie, port_entity,  # noqa: E402
                    tier_for_switch)

PORT_FIELDS = ['rx_packets', 'tx_packets', 'rx_bytes', 'tx_bytes', 'rx_dropped', 'tx_dropped',
               'rx_errors', 'tx_errors']
RELATIVE_COST = {'M': 1.0, 'I': 0.2, 'L': 0.6}       # PROVISIONAL (D9) modelling assumption
CLK_TCK = os.sysconf('SC_CLK_TCK')
_RUN = [True]


def _stop(*_):
    _RUN[0] = False


class Collector:
    def __init__(self, a):
        self.a = a
        self.iv = a.interval
        self.run_id = os.path.basename(os.path.abspath(a.run_dir))
        self.raw_dir = os.path.join(a.run_dir, 'raw')
        self.norm_dir = os.path.join(a.run_dir, 'normalized')
        os.makedirs(self.raw_dir, exist_ok=True)
        os.makedirs(self.norm_dir, exist_ok=True)
        # Collector-owned files rotate + compress (TELEMETRY_DESIGN.md §12). The probe agent's
        # probe_windows.jsonl is written by another process and is not rotated (small: ~5 MB/h).
        for k, v in (('keep_plain', False), ('rotate_seconds', 600.0), ('rotate_mb', 50.0)):
            if not hasattr(a, k):
                setattr(a, k, v)                       # defaults for programmatic callers
        self.manifest = Manifest(os.path.join(a.run_dir, 'rotation_manifest.jsonl'))
        self.compressor = Compressor(self.manifest, keep_plain=a.keep_plain)
        self.compressor.start()
        paths = {'f_tel': os.path.join(self.norm_dir, 'telemetry.jsonl'),
                 'f_gt': os.path.join(self.norm_dir, 'ground_truth.jsonl'),
                 'f_rstats': os.path.join(self.raw_dir, 'ryu_stats.jsonl'),
                 'f_revents': os.path.join(self.raw_dir, 'ryu_events.jsonl')}
        self.recovered = {}
        for attr, path in paths.items():
            self.recovered[attr] = recover(path, self.manifest, self.compressor, a.keep_plain)
            if a.rotate_seconds > 0 or a.rotate_mb > 0:
                setattr(self, attr, RotatingJsonl(path, self.manifest, self.compressor,
                                                  a.rotate_seconds if a.rotate_seconds > 0 else 1e12,
                                                  int(a.rotate_mb * 1e6) if a.rotate_mb > 0 else 1 << 62))
            else:
                setattr(self, attr, open(path, 'a', buffering=1))
        self.last_cycle_ms = None
        # Storage protection (STORAGE_MONITOR.md): periodic lightweight checks; CRITICAL -> safe stop.
        self.storage = StorageMonitor(a.run_dir, getattr(a, 'storage_config', None), run_dir=a.run_dir)
        self._storage_next = 0.0
        self.stop_reason = None
        self.probe_path = a.probe_windows or os.path.join(self.raw_dir, 'probe_windows.jsonl')
        self.state_path = os.path.join(a.run_dir, 'state.json')
        self.st = self._load_state()
        self.restarted = self.st.get('cycles', 0) > 0
        self.connected = set()
        self.policy = {}
        self.pids = {}
        self.t_start = time.time()
        self._emit_meta()
        self._emit_config()

    # ------------------------------------------------------------------ io
    def _load_state(self):
        try:
            with open(self.state_path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {'stats_seq': 0, 'event_seq': 0, 'probe_offset': 0, 'flow_prev': {},
                    'flow_keys': {}, 'port_prev': {}, 'last_reply': {}, 'probe_last_window': {},
                    'gt_prev': {}, 'policy_change_t': {}, 'cycles': 0}

    def checkpoint(self):
        tmp = self.state_path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(self.st, f)
        os.replace(tmp, self.state_path)

    def emit(self, source, tier, t_start, t_end, t_avail, entity, values, valid=True,
             reason=None, flags=None, kind='sample', rid=None):
        rec = {'schema': SCHEMA_VERSION, 'run_id': self.run_id, 'source': source, 'tier': tier,
               'kind': kind, 't_start': t_start, 't_end': t_end, 't_avail': t_avail,
               'interval_s': (t_end - t_start) if (t_start is not None and t_end is not None) else None,
               'entity': entity, 'values': values, 'valid': valid, 'missing_reason': reason,
               'flags': flags or [], 't_collect': time.time()}
        if rid is not None:
            # Deterministic record id: a cycle re-processed after a hard kill (before its checkpoint)
            # produces the same rid, and readers drop the repeat (exactly-once at read time).
            rec['rid'] = rid
        (self.f_gt if tier == 'G' else self.f_tel).write(json.dumps(rec) + '\n')

    def _emit_meta(self):
        meta = {'run_id': self.run_id, 'schema': SCHEMA_VERSION, 'started': time.time(),
                'restart': self.restarted, 'interval_s': self.iv, 'ryu': self.a.ryu,
                'probe_windows': self.probe_path, 'ground_truth': self.a.gt, 'pid': os.getpid(),
                'clock': 'CLOCK_REALTIME epoch seconds (time.time); single host'}
        with open(os.path.join(self.a.run_dir, 'meta.jsonl'), 'a') as f:
            f.write(json.dumps(meta) + '\n')

    def _emit_config(self):
        t = time.time()
        for u in U.UNDERLAYS:
            for d in ('AB', 'BA'):
                p = U.NOMINAL[u][d]
                self.emit('config', 'E', t, t, t, {'underlay': u, 'direction': d},
                          {'contract_rate_mbit': p['rate_mbit'], 'contract_buffer_bytes': p['buffer_bytes'],
                           'contract_base_rtt_ms': sum(U.NOMINAL[u][x]['delay_ms'] for x in ('AB', 'BA')),
                           'relative_cost': RELATIVE_COST[u]}, flags=['provisional_cost'])

    def _get(self, path):
        with urllib.request.urlopen(self.a.ryu + path, timeout=0.8) as r:
            return json.loads(r.read().decode())

    # ------------------------------------------------------------------ controller
    def controller(self):
        t_req = time.time()
        try:
            s = self._get('/sdwan/state')
        except Exception as e:
            self.emit('controller', 'C', t_req, t_req, t_req, {'item': 'state'}, {}, False,
                      'controller_unreachable', kind='missing', flags=[str(e)[:80]])
            return False
        t = s.get('t', time.time())
        self.connected = set(s.get('connected', []))
        self.policy = dict(s.get('policy', {}))
        self.emit('controller', 'C', t, t, t, {'item': 'state'},
                  {'connected_switches': len(self.connected), 'migrations_total': s.get('migrations'),
                   'packet_in_total': s.get('packet_in', {}).get('total'),
                   'ofp_errors_total': len(s.get('errors', []))})
        desired = s.get('desired', self.policy)
        applied = s.get('applied', {})
        for cls in U.CLASS_HOSTS:
            u = desired.get(cls)
            pc = self.st['policy_change_t'].get(cls)
            a_sa, a_sb = applied.get('sA', {}).get(cls), applied.get('sB', {}).get(cls)
            self.emit('controller', 'C', t, t, t, {'item': 'policy', 'class': cls},
                      {'policy_underlay': u, 'applied_underlay_sA': a_sa, 'applied_underlay_sB': a_sb,
                       'policy_applied': (u is not None and a_sa == u and a_sb == u),
                       'seconds_since_policy_change': (t - pc) if pc else None},
                      valid=u is not None, reason=None if u else 'no_policy')
        rc = s.get('reconcile', {})
        self.emit('controller', 'C', t, t, t, {'item': 'reconcile'},
                  {'policy_consistent': s.get('policy_consistent'), 'reconciliations_total': rc.get('runs'),
                   'reconcile_installed_total': rc.get('installed'),
                   'reconcile_removed_total': rc.get('removed'), 'reconcile_failed_total': rc.get('failed')},
                  valid='reconcile' in s, reason=None if 'reconcile' in s else 'not_reported')
        return True

    # ------------------------------------------------------------------ OpenFlow stats
    def stats(self):
        try:
            r = self._get('/telemetry/stats?since=%d' % self.st['stats_seq'])
        except Exception:
            return
        last = self.st['stats_seq']
        if r['latest_seq'] < last:                       # Ryu restarted: sequence went back
            self.emit('controller', 'C', None, time.time(), time.time(), {'item': 'ryu'}, {}, False,
                      'ryu_restart', kind='missing')
            self.st['stats_seq'] = last = 0
            r = self._get('/telemetry/stats?since=0')
        if last and r['oldest_seq'] and r['oldest_seq'] > last + 1:
            t = time.time()
            self.emit('controller', 'C', None, t, t, {'item': 'ryu_ring'},
                      {'lost_seq_first': last + 1, 'lost_seq_last': r['oldest_seq'] - 1}, False,
                      'ryu_buffer_overrun', kind='missing')
        items = sorted(r['items'], key=lambda x: (x['seq']))
        # flows before ports within the batch, so port background can use this cycle's flow deltas
        flow_inport = {}
        for it in items:
            self.f_rstats.write(json.dumps(it) + '\n')
        for it in [i for i in items if i['kind'] == 'flow'] + [i for i in items if i['kind'] == 'port']:
            self.st['stats_seq'] = max(self.st['stats_seq'], it['seq'])
            sw = it['switch']
            tier = tier_for_switch(sw)
            src = 'of_flow' if it['kind'] == 'flow' else 'of_port'
            if not it.get('complete'):
                self.emit(src, tier, it['t_request'], it['t_request'], it['t_request'],
                          {'switch': sw}, {}, False, it.get('reason', 'incomplete'), kind='missing',
                          rid='ryu:%d:%.6f:missing' % (it['seq'], it['t_request']))
                continue
            t_rep = it['t_reply']
            self.st['last_reply'][sw] = t_rep
            flags_common = ['late'] if t_rep - it['t_request'] > 0.5 * self.iv else []
            if it['kind'] == 'flow':
                keys = []
                for row in it['body']:
                    k = flow_key(sw, row)
                    keys.append(k)
                    prev = self.st['flow_prev'].get(k)
                    vals, ok, reason, flags = counter_delta(
                        prev, row, ['packets', 'bytes'], self.iv,
                        prev['t'] if prev else None, t_rep)
                    vals['duration_s'] = row['dur_s'] + row['dur_ns'] / 1e9
                    ent = decode_cookie(row['cookie'], sw, row.get('match'))
                    ent.update(switch=sw, cookie='0x%x' % row['cookie'], priority=row['priority'],
                               in_port=row.get('match', {}).get('in_port'), key=k)
                    t_s = t_rep - vals['interval_s'] if ok else t_rep
                    self.emit('of_flow', tier, t_s, t_rep, t_rep, ent, vals, ok, reason,
                              flags + flags_common, rid='ryu:%d:%.6f:%s' % (it['seq'], it['t_request'], k))
                    if ok and ent.get('in_port') is not None:
                        d = flow_inport.setdefault(sw, {})
                        d[ent['in_port']] = d.get(ent['in_port'], 0) + vals['delta_bytes']
                    row = dict(row)
                    row['t'] = t_rep
                    row.pop('match', None)
                    self.st['flow_prev'][k] = row
                for k in expired_keys(self.st['flow_keys'].get(sw, []), keys):
                    self.emit('of_flow', tier, None, t_rep, t_rep, {'switch': sw, 'key': k}, {}, False,
                              'flow_expired', kind='expired', rid='ryu:%d:%.6f:expired:%s' % (it['seq'], it['t_request'], k))
                    self.st['flow_prev'].pop(k, None)
                self.st['flow_keys'][sw] = keys
            else:
                for row in it['body']:
                    k = '%s|%d' % (sw, row['port_no'])
                    prev = self.st['port_prev'].get(k)
                    vals, ok, reason, flags = counter_delta(
                        prev, row, PORT_FIELDS, self.iv, prev['t'] if prev else None, t_rep)
                    ent = port_entity(sw, row['port_no'])
                    if ok and tier == 'E' and sw in flow_inport:
                        vals['rx_unclassified_bytes'] = vals['delta_rx_bytes'] - \
                            flow_inport[sw].get(row['port_no'], 0)
                        flags = flags + ['unclassified_approx']
                    t_s = t_rep - vals['interval_s'] if ok else t_rep
                    self.emit('of_port', tier, t_s, t_rep, t_rep, ent, vals, ok, reason,
                              flags + flags_common, rid='ryu:%d:%.6f:%s' % (it['seq'], it['t_request'], k))
                    row = dict(row)
                    row['t'] = t_rep
                    self.st['port_prev'][k] = row

    def missing_check(self):
        now = time.time()
        for sw in U.DPIDS:
            tier = tier_for_switch(sw)
            if sw not in self.connected:
                self.emit('of_flow', tier, now - self.iv, now, now, {'switch': sw}, {}, False,
                          'switch_disconnected', kind='missing')
            elif now - self.st['last_reply'].get(sw, self.t_start) > 2.5 * self.iv:
                self.emit('of_flow', tier, now - self.iv, now, now, {'switch': sw}, {}, False,
                          'no_stats_reply', kind='missing')

    # ------------------------------------------------------------------ events
    def events(self):
        try:
            r = self._get('/telemetry/events?since=%d' % self.st['event_seq'])
        except Exception:
            return
        if r['latest_seq'] < self.st['event_seq']:
            self.st['event_seq'] = 0
            r = self._get('/telemetry/events?since=0')
        for e in r['items']:
            self.st['event_seq'] = max(self.st['event_seq'], e['seq'])
            self.f_revents.write(json.dumps(e) + '\n')
            t = e['t']
            ent = {'item': 'event', 'type': e['type'], 'switch': e.get('switch')}
            vals = {k: v for k, v in e.items() if k not in ('seq', 't', 'type', 'switch', 'match')}
            self.emit('event', 'C', t, t, t, ent, vals, rid='ev:%d:%.6f' % (e['seq'], t))
            if e['type'] == 'policy_change':
                self.st['policy_change_t'][e['class']] = e.get('t_end', t)
            if e['type'] == 'flow_removed':
                sw = e['switch']
                dent = decode_cookie(e['cookie'], sw, e.get('match'))
                dent.update(switch=sw, cookie='0x%x' % e['cookie'], priority=e['priority'])
                self.emit('of_flow', tier_for_switch(sw), t, t, t, dent,
                          {'packets': e['packets'], 'bytes': e['bytes'],
                           'duration_s': e['dur_s'] + e['dur_ns'] / 1e9},
                          True, None, ['final_counters'], kind='removed',
                          rid='ev:%d:%.6f:removed' % (e['seq'], t))

    # ------------------------------------------------------------------ probes
    def probes(self):
        try:
            with open(self.probe_path, 'rb') as f:
                f.seek(self.st['probe_offset'])
                data = f.read()
        except OSError:
            return
        end = data.rfind(b'\n')
        if end < 0:
            return
        self.st['probe_offset'] += end + 1
        W = self.a.probe_window
        for line in data[:end].split(b'\n'):
            if not line.strip():
                continue
            try:
                w = json.loads(line)
                u = w['underlay']
            except (ValueError, KeyError):
                t = time.time()
                self.emit('probe', 'P', None, t, t, {'item': 'probe_file'}, {}, False,
                          'malformed_probe_record', kind='missing')
                continue
            lastw = self.st['probe_last_window'].get(u)
            if lastw is not None and w['window_start'] - lastw > 1.5 * W:
                k = lastw + W
                while k < w['window_start'] - 0.5 * W:
                    self.emit('probe', 'P', k, k + W, w['t_avail'], {'underlay': u}, {}, False,
                              'probe_window_missing', kind='missing', rid='probe-miss:%s:%.3f' % (u, k))
                    k += W
            self.st['probe_last_window'][u] = max(lastw or 0, w['window_start'])
            vals = {k: w.get(k) for k in ('sent', 'replies', 'lost_fwd', 'lost_rev', 'lost_unknown',
                                          'loss_rtt_ratio', 'n_rtt', 'rtt_min_ms', 'rtt_median_ms',
                                          'rtt_mean_ms', 'rtt_p95_ms', 'rtt_max_ms',
                                          'jitter_rfc3550_fwd_ms', 'jitter_rfc3550_rev_ms')}
            self.emit('probe', 'P', w['window_start'], w['window_end'], w['t_avail'],
                      {'underlay': u, 'port': w['port'], 'seq_first': w['seq_first'],
                       'seq_last': w['seq_last']}, vals, w['valid'], w['missing_reason'],
                      rid='probe:%s:%.3f' % (u, w['window_start']))

    # ------------------------------------------------------------------ overhead
    def _discover(self):
        pats = {'ryu': 'ryu-manager', 'probe_agent': 'probe.py agent',
                'probe_reflector': 'probe.py reflector'}
        found = {'collector': os.getpid()}
        for pid in os.listdir('/proc'):
            if not pid.isdigit():
                continue
            try:
                with open('/proc/%s/cmdline' % pid, 'rb') as f:
                    cmd = f.read().replace(b'\0', b' ').decode(errors='replace')
            except OSError:
                continue
            for name, p in pats.items():
                if p in cmd and 'sudo' not in cmd.split(' ')[0]:
                    found[name] = int(pid)
        self.pids = found

    def system(self):
        t = time.time()
        if self.st['cycles'] % 10 == 0 or not self.pids:
            self._discover()
        with open('/proc/stat') as f:
            cpu = [int(x) for x in f.readline().split()[1:9]]
        prev = self.st.get('cpu_prev')
        vals = {}
        if prev:
            d = [c - p for c, p in zip(cpu, prev['cpu'])]
            tot = max(1, sum(d))
            vals.update(cpu_idle_pct=100.0 * (d[3] + d[4]) / tot, cpu_steal_pct=100.0 * d[7] / tot,
                        cpu_busy_pct=100.0 - 100.0 * (d[3] + d[4]) / tot)
        mem = {}
        with open('/proc/meminfo') as f:
            for line in f:
                k, v = line.split(':')
                mem[k] = int(v.split()[0])
        vals.update(mem_total_kb=mem['MemTotal'], mem_available_kb=mem['MemAvailable'])
        vals['collector_cycle_ms'] = self.last_cycle_ms
        vals['compress_queue'] = self.compressor.q.qsize()
        self.emit('system', 'O', prev['t'] if prev else t, t, t, {'item': 'vm'}, vals,
                  valid=prev is not None, reason=None if prev else 'first_sample')
        self.st['cpu_prev'] = {'cpu': cpu, 't': t}
        pprev = self.st.setdefault('proc_prev', {})
        for name, pid in self.pids.items():
            try:
                with open('/proc/%d/stat' % pid) as f:
                    fs = f.read().rsplit(')', 1)[1].split()
                ticks = int(fs[11]) + int(fs[12])
                with open('/proc/%d/status' % pid) as f:
                    rss = int(re.search(r'VmRSS:\s+(\d+)', f.read()).group(1))
            except (OSError, AttributeError, IndexError, ValueError):
                self.emit('system', 'O', t, t, t, {'item': 'process', 'name': name, 'pid': pid}, {},
                          False, 'process_gone', kind='missing')
                continue
            pv = pprev.get(name)
            v = {'rss_kb': rss}
            ok = pv is not None and pv['pid'] == pid and t > pv['t']
            if ok:
                v['cpu_pct'] = 100.0 * (ticks - pv['ticks']) / CLK_TCK / (t - pv['t'])
            self.emit('system', 'O', pv['t'] if ok else t, t, t, {'item': 'process', 'name': name,
                                                                   'pid': pid}, v, ok,
                      None if ok else 'first_sample')
            pprev[name] = {'pid': pid, 'ticks': ticks, 't': t}

    # ------------------------------------------------------------------ ground truth
    def ground_truth(self):
        t = time.time()
        out = subprocess.run(['tc', '-s', 'qdisc', 'show'], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True).stdout
        want = set(U.all_stage_ifaces())
        cur = None
        blocks = []
        for line in out.splitlines():
            m = re.match(r'qdisc (\S+) (\S+) .*dev (\S+)', line)
            if m:
                cur = {'qdisc': m.group(1), 'handle': m.group(2), 'dev': m.group(3)}
                blocks.append(cur)
                continue
            if cur is None:
                continue
            m = re.search(r'Sent (\d+) bytes (\d+) pkt \(dropped (\d+), overlimits (\d+)', line)
            if m:
                cur.update(sent_bytes=int(m.group(1)), sent_pkts=int(m.group(2)),
                           dropped=int(m.group(3)), overlimits=int(m.group(4)))
            m = re.search(r'backlog (\d+)b (\d+)p', line)
            if m:
                cur.update(backlog_bytes=int(m.group(1)), backlog_pkts=int(m.group(2)))
        for b in blocks:
            if b['dev'] not in want or b['qdisc'] not in ('bfifo', 'netem') or 'sent_bytes' not in b:
                continue
            k = '%s|%s' % (b['dev'], b['qdisc'])
            pv = self.st['gt_prev'].get(k)
            v = dict(b)
            ok = pv is not None and b['sent_bytes'] >= pv['sent_bytes'] and t > pv['t']
            if ok:
                dt = t - pv['t']
                v.update(rate_bps=(b['sent_bytes'] - pv['sent_bytes']) * 8 / dt,
                         delta_dropped=b['dropped'] - pv['dropped'])
            self.emit('gt_qdisc', 'G', pv['t'] if ok else t, t, t, {'dev': b['dev'], 'qdisc': b['qdisc']},
                      v, ok, None if ok else ('first_sample' if pv is None else 'counter_reset'))
            self.st['gt_prev'][k] = dict(b, t=t)
        for intf, field in (('uIa-eth3', 'rx_bytes'), ('uIb-eth3', 'tx_bytes')):
            try:
                with open('/sys/class/net/%s/statistics/%s' % (intf, field)) as f:
                    val = int(f.read())
            except OSError:
                continue
            k = 'cross|%s|%s' % (intf, field)
            pv = self.st['gt_prev'].get(k)
            ok = pv is not None and val >= pv['v'] and t > pv['t']
            v = {field: val}
            if ok:
                v['rate_bps'] = (val - pv['v']) * 8 / (t - pv['t'])
            self.emit('gt_counter', 'G', pv['t'] if ok else t, t, t, {'item': 'cross', 'intf': intf},
                      v, ok, None if ok else 'first_sample')
            self.st['gt_prev'][k] = {'v': val, 't': t}

    # ------------------------------------------------------------------ loop
    def cycle(self):
        t0 = time.time()
        self.controller()
        self.stats()
        self.events()
        self.probes()
        self.system()
        if self.a.gt:
            self.ground_truth()
        self.missing_check()
        self.storage_check()
        self.st['cycles'] += 1
        self.checkpoint()
        self.last_cycle_ms = (time.time() - t0) * 1000.0

    def storage_check(self, force=False):
        now = time.time()
        if not force and now < self._storage_next:
            return
        self._storage_next = now + self.storage.cfg.get('check_interval_s', 30)
        s = self.storage.check(context='collector %s' % self.run_id)
        self.emit('storage', 'O', s['t'], s['t'], s['t'], {'item': 'filesystem', 'path': s['path']},
                  {k: s[k] for k in ('level', 'total_bytes', 'used_bytes', 'avail_bytes', 'used_pct',
                                     'run_bytes', 'consumption_bytes_per_s', 'est_s_to_critical')})
        if s['level'] == CRITICAL and self.stop_reason is None:
            self.stop_reason = 'insufficient_storage'
            print('STORAGE CRITICAL: collector stops at the end of this cycle; files are flushed and '
                  'closed, all collected data is kept. Nothing is deleted or moved.', flush=True)

    def write_status(self, status, extra=None):
        st = {'run_id': self.run_id, 'status': status, 't': time.time(), 'stop_reason': self.stop_reason,
              'storage': {k: (self.storage.last or {}).get(k) for k in
                          ('level', 'avail_bytes', 'used_pct', 'run_bytes')}}
        st.update(extra or {})
        name = getattr(self.a, 'status_file', None) or 'run_status.json'
        tmp = os.path.join(self.a.run_dir, name + '.tmp')
        with open(tmp, 'w') as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, os.path.join(self.a.run_dir, name))

    def close(self):
        for attr in ('f_tel', 'f_gt', 'f_rstats', 'f_revents'):
            try:
                getattr(self, attr).close()
            except Exception:
                pass
        self.compressor.stop(timeout=60)          # pending work left on disk is finished by recover()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--ryu', default='http://127.0.0.1:8080')
    ap.add_argument('--interval', type=float, default=1.0)
    ap.add_argument('--probe-windows', default=None)
    ap.add_argument('--probe-window', type=float, default=1.0)
    ap.add_argument('--gt', action='store_true', help='also collect ground truth (tier G, separate file)')
    ap.add_argument('--duration', type=float, default=0, help='stop after N seconds (0 = run)')
    ap.add_argument('--rotate-seconds', type=float, default=600.0, help='rotate active files after N s (0 = off)')
    ap.add_argument('--rotate-mb', type=float, default=50.0, help='rotate active files at N MB (0 = off)')
    ap.add_argument('--keep-plain', action='store_true', help='keep plain segments after verified gzip')
    ap.add_argument('--storage-config', default=None, help='storage thresholds JSON (default config/storage_monitor.json)')
    ap.add_argument('--status-file', default='run_status.json',
                    help='status file name inside --run-dir (the experiment runner owns run_status.json)')
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    os.makedirs(a.run_dir, exist_ok=True)
    try:
        StorageMonitor(a.run_dir, a.storage_config, run_dir=a.run_dir).preflight('collector start')
    except InsufficientStorage as e:
        with open(os.path.join(a.run_dir, a.status_file), 'w') as f:
            json.dump({'status': 'refused_insufficient_storage', 't': time.time(), 'message': str(e)}, f, indent=1)
        return 3
    c = Collector(a)
    c.write_status('running')
    t_end = time.time() + a.duration if a.duration else None
    nxt = time.time()
    while _RUN[0] and (t_end is None or time.time() < t_end) and c.stop_reason is None:
        c.cycle()
        nxt += a.interval
        delay = nxt - time.time()
        if delay < 0:                       # fell behind: skip, do not burst
            nxt = time.time()
            delay = 0
        end = time.time() + delay
        while _RUN[0] and time.time() < end:
            time.sleep(min(0.1, end - time.time()))
    c.checkpoint()
    c.close()
    c.write_status('stopped_insufficient_storage' if c.stop_reason else 'completed')
    return 4 if c.stop_reason else 0


if __name__ == '__main__':
    sys.exit(main())
