#!/usr/bin/python3
"""Figures for the Farsi project guide (PROJECT_GUIDE_FA.docx). No root; reads existing results only.

  python3 -B docs/fa_guide/make_figures.py
"""

import glob
import gzip
import json
import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'docs', 'fa_guide', 'figures')
DS = os.path.join(ROOT, 'dataset', 'processed', 'ds-f671ac13e101-h5', 'samples.jsonl.gz')
C = {'M': '#2a6fdb', 'I': '#e07b00', 'L': '#2e9e5b', 'edge': '#555555', 'host': '#7a4fbf', 'x': '#c0392b'}
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10})


def box(ax, x, y, w, h, text, fc, ec='#333', fs=9, tc='white', r=0.02):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0.01,rounding_size=%g' % r, fc=fc, ec=ec, lw=1))
    ax.text(x + w / 2, y + h / 2, text, ha='center', va='center', fontsize=fs, color=tc)


def line(ax, a, b, c='#444', lw=1.2, ls='-'):
    ax.plot([a[0], b[0]], [a[1], b[1]], color=c, lw=lw, ls=ls, zorder=0)


def topology():
    fig, ax = plt.subplots(figsize=(11, 5.6))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 6)
    ax.axis('off')
    hosts_a = [('hAv\nVoIP 10.0.0.11', 4.6), ('hAb\nBulk 10.0.0.12', 3.0), ('hAp\nProbe 10.0.0.13', 1.4)]
    hosts_b = [('hBv\nVoIP 10.0.0.21', 4.6), ('hBb\nBulk 10.0.0.22', 3.0), ('hBp\nProbe 10.0.0.23', 1.4)]
    for t, y in hosts_a:
        box(ax, 0.1, y - 0.35, 1.3, 0.7, t, C['host'], fs=8)
        line(ax, (1.4, y), (2.0, 3.0))
    for t, y in hosts_b:
        box(ax, 9.6, y - 0.35, 1.3, 0.7, t, C['host'], fs=8)
        line(ax, (9.6, y), (9.0, 3.0))
    box(ax, 2.0, 2.5, 0.9, 1.0, 'sA\nedge', C['edge'])
    box(ax, 8.1, 2.5, 0.9, 1.0, 'sB\nedge', C['edge'])
    rows = [('M', 4.9, 'MPLS-like  10/10 Mbit/s, 25 kB, RTT 20 ms'),
            ('I', 3.0, 'Internet-like  20/20 Mbit/s, 250 kB, RTT 40 ms'),
            ('L', 1.1, 'LTE-like  10/5 Mbit/s, 250/125 kB, RTT 60 ms')]
    for u, y, lbl in rows:
        box(ax, 3.7, y - 0.3, 0.9, 0.6, 'u%sa' % u, C[u])
        box(ax, 6.4, y - 0.3, 0.9, 0.6, 'u%sb' % u, C[u])
        line(ax, (2.9, 3.0), (3.7, y), C[u], 1.6)
        line(ax, (7.3, y), (8.1, 3.0), C[u], 1.6)
        line(ax, (4.6, y), (6.4, y), C[u], 4)
        ax.text(5.5, y + 0.42, lbl, ha='center', fontsize=8.5, color=C[u])
        ax.text(3.05 if u != 'I' else 3.0, (3.0 + y) / 2 + (0.15 if u == 'M' else -0.15 if u == 'L' else 0.12),
                'sA-eth1%d' % {'M': 1, 'I': 2, 'L': 3}[u], fontsize=7, color='#333')
        ax.text(4.65, y - 0.55, 'u%sa-eth2: HTB+bfifo' % u, fontsize=7, color='#333')
    box(ax, 3.55, 3.85, 0.9, 0.5, 'xIa', C['x'], fs=8)
    box(ax, 6.55, 3.85, 0.9, 0.5, 'xIb', C['x'], fs=8)
    line(ax, (4.0, 3.85), (4.15, 3.3), C['x'], 1, '--')
    line(ax, (7.0, 3.85), (6.85, 3.3), C['x'], 1, '--')
    ax.text(5.5, 3.95, 'cross-traffic (S4)', ha='center', fontsize=8, color=C['x'])
    ax.text(5.5, 0.15, 'Ryu controller (OpenFlow 1.3, 127.0.0.1:6653; REST 8080) controls all 8 OVS switches  |  '
            'stage 2 = netem on sA/sB-eth1X (delay/loss)  ->  stage 1 = HTB rate + bfifo buffer on uXa/uXb-eth2 (P2)',
            ha='center', fontsize=8, color='#333')
    ax.set_title('Fig. 1  SD-WAN emulation topology: 8 switches, 8 hosts, 17 links, 3 logical underlays', fontsize=11)
    fig.savefig(os.path.join(OUT, 'fig1_topology.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


def roadmap():
    fig, ax = plt.subplots(figsize=(13, 4.2))
    ax.set_xlim(0, 13)
    ax.set_ylim(0, 4.2)
    ax.axis('off')
    steps = [('Phase 0\nEnvironment\nRyu-OVS, tc,\nmigration', 'done'), ('Phase 1\nTopology\n55/55', 'done'),
             ('Phase 2\nShaping/queues\nP2 placement\n57 cases', 'done'), ('Telemetry\n49/49\n+ resync 32/32\n+ rotation 15/15', 'done'),
             ('Dataset design\n+ storage\nmonitor', 'done'), ('Pilot\n12 runs\n3,960 samples', 'done'),
             ('Dataset v2\n60/60 runs\n9,000 samples\naudited', 'done'), ('ML models\ncomparison', 'next'),
             ('Decision Engine\n+ optimizer', 'todo'), ('Evaluation\n+ paper', 'todo')]
    col = {'done': '#2e9e5b', 'next': '#e07b00', 'todo': '#9aa5b1'}
    w = 1.15
    for i, (t, st) in enumerate(steps):
        x = 0.1 + i * 1.28
        box(ax, x, 1.4, w, 1.9, t, col[st], fs=7.5)
        if i:
            ax.annotate('', xy=(x, 2.35), xytext=(x - 0.13, 2.35), arrowprops=dict(arrowstyle='->', lw=1))
    for k, (lab, c) in enumerate((('completed and validated', col['done']), ('next step', col['next']),
                                  ('not started', col['todo']))):
        box(ax, 0.3 + k * 3.2, 0.4, 0.35, 0.35, '', c)
        ax.text(0.75 + k * 3.2, 0.57, lab, va='center', fontsize=9)
    ax.set_title('Fig. 2  Project roadmap and status (2026-11-16)', fontsize=11)
    fig.savefig(os.path.join(OUT, 'fig2_roadmap.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


def dataflow():
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 5)
    ax.axis('off')
    box(ax, 0.2, 3.6, 2.0, 0.9, 'Mininet + OVS\n(P2 topology, tc)', '#555')
    box(ax, 0.2, 2.2, 2.0, 0.9, 'Ryu controller\nstats / policy REST', '#555')
    box(ax, 0.2, 0.8, 2.0, 0.9, 'Traffic generators\nvoip / bulk / cross', '#7a4fbf')
    box(ax, 3.0, 3.6, 2.2, 0.9, 'probe.py (TWAMP-light)\nRTT, loss, jitter', '#2a6fdb')
    box(ax, 3.0, 2.2, 2.2, 0.9, 'collector.py\nnormalized/telemetry.jsonl\ntiers E / P / C', '#2a6fdb')
    box(ax, 3.0, 0.8, 2.2, 0.9, 'gt_app/ (tier L)\nVoIP packets, Bulk rx\n= LABEL SOURCE', '#c0392b')
    box(ax, 6.0, 2.2, 2.2, 0.9, 'dataset/builder.py\nfeatures: t_avail <= T\nlabel: [T, T+5 s)', '#e07b00')
    box(ax, 6.0, 0.8, 2.2, 0.9, 'runner.py\nrun_config, manifest,\nrun_status (validated)', '#555')
    box(ax, 8.9, 2.2, 1.9, 0.9, 'samples.jsonl.gz\n+ metadata, splits,\nmissing report', '#2e9e5b')
    box(ax, 8.9, 0.8, 1.9, 0.9, 'quality report\n(pilot / v2)', '#2e9e5b')
    for a, b in [((2.2, 4.05), (3.0, 4.05)), ((2.2, 2.65), (3.0, 2.65)), ((2.2, 1.25), (3.0, 1.25)),
                 ((4.1, 3.6), (4.1, 3.1)), ((5.2, 2.65), (6.0, 2.65)), ((5.2, 1.25), (6.0, 2.4)),
                 ((7.1, 1.7), (7.1, 2.2)), ((8.2, 2.65), (8.9, 2.65)), ((9.85, 2.2), (9.85, 1.7))]:
        ax.annotate('', xy=b, xytext=a, arrowprops=dict(arrowstyle='->', lw=1.2))
    ax.text(5.5, 4.65, 'Features (E/P/C) and labels (L) are stored separately; ground truth (G) and overhead (O) are never features',
            ha='center', fontsize=9, color='#c0392b')
    ax.set_title('Fig. 3  Data flow: emulation -> telemetry and ground truth -> dataset', fontsize=11)
    fig.savefig(os.path.join(OUT, 'fig3_dataflow.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


def gates():
    fig, ax = plt.subplots(figsize=(11, 2.6))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 2.6)
    ax.axis('off')
    st = [('unit tests\n(no root)\n88 tests', '#555'), ('G1 runner\nintegration\n42 checks', '#2a6fdb'),
          ('G2 regression\n55/49/32/15', '#2a6fdb'), ('G3 calibration\n6 runs + gate\nC1-C9', '#e07b00'),
          ('G4 matrix\n60 runs\n(deadline)', '#e07b00'), ('builder +\nquality report\n(no root)', '#2e9e5b')]
    for i, (t, c) in enumerate(st):
        x = 0.15 + i * 1.8
        box(ax, x, 0.5, 1.5, 1.4, t, c, fs=8)
        if i:
            ax.annotate('', xy=(x, 1.2), xytext=(x - 0.3, 1.2), arrowprops=dict(arrowstyle='->', lw=1.2))
    ax.text(5.5, 0.15, 'Each gate must pass before the next starts (validation/expanded_pipeline.sh)', ha='center', fontsize=9)
    ax.set_title('Fig. 4  Gated execution pipeline for dataset generation', fontsize=11)
    fig.savefig(os.path.join(OUT, 'fig4_gates.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


def episodes():
    fig, ax = plt.subplots(figsize=(11, 2.4))
    seg = [(0, 10, 'warm-up', '#bbbbbb'), (10, 20, 'baseline', '#9ad0a5'), (20, 35, 'episode 1', '#e07b00'),
           (35, 45, 'recovery', '#9ad0a5'), (45, 60, 'episode 2', '#e07b00'), (60, 70, 'recovery', '#9ad0a5'),
           (70, 85, 'episode 3', '#e07b00'), (85, 90, 'rec.', '#9ad0a5')]
    for s, e, t, c in seg:
        ax.barh(0, e - s, left=s, color=c, edgecolor='white')
        ax.text((s + e) / 2, 0, t, ha='center', va='center', fontsize=8)
    ax.set_yticks([])
    ax.set_xlim(0, 90)
    ax.set_xlabel('seconds since traffic start (decisions every 1 s from 10 s to 85 s; label window = next 5 s)')
    ax.set_title('Fig. 5  Dataset v2 run schedule (90 s): severities per episode are moderate/severe (seeded order)',
                 fontsize=10)
    fig.savefig(os.path.join(OUT, 'fig5_episodes.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


def pilot_charts():
    with gzip.open(DS, 'rt') as f:
        S = [json.loads(l) for l in f]
    combos = [('voip', 'M'), ('voip', 'I'), ('voip', 'L'), ('bulk', 'M'), ('bulk', 'I'), ('bulk', 'L')]
    n = [sum(1 for s in S if (s['app_class'], s['underlay']) == c) for c in combos]
    v = [sum(s['label'] for s in S if (s['app_class'], s['underlay']) == c) for c in combos]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    lab = ['%s / %s' % c for c in combos]
    ax.bar(lab, [x - y for x, y in zip(n, v)], color='#9ad0a5', label='compliant (label 0)')
    ax.bar(lab, v, bottom=[x - y for x, y in zip(n, v)], color='#c0392b', label='violation (label 1)')
    for i, (a, b) in enumerate(zip(n, v)):
        ax.text(i, a + 8, '%d / %d' % (b, a), ha='center', fontsize=8)
    ax.set_ylabel('samples')
    ax.set_ylim(0, 760)
    ax.legend(fontsize=8, loc='upper left')
    ax.set_title('Fig. 6  Pilot (12 runs, SLA v1): samples and violations per class / underlay', fontsize=10)
    fig.savefig(os.path.join(OUT, 'fig6_pilot_labels.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)

    runs = sorted({s['run_id'] for s in S})
    mx = []
    for r in runs:
        x = [s['label_meta']['rtt_mean_ms'] for s in S if s['run_id'] == r and s['app_class'] == 'voip']
        mx.append(max(x))
    fig, ax = plt.subplots(figsize=(9, 3.6))
    ax.bar([r.replace('-c2-r5-s1', '') for r in runs], mx, color='#2a6fdb')
    ax.axhline(200, color='#c0392b', ls='--', lw=1.2)
    ax.text(len(runs) - 0.5, 203, 'SLA v1 = 200 ms (pilot)', ha='right', fontsize=8, color='#c0392b')
    ax.axhline(140, color='#e07b00', ls='--', lw=1.2)
    ax.text(len(runs) - 0.5, 143, 'SLA v2 = 140 ms', ha='right', fontsize=8, color='#e07b00')
    ax.set_ylabel('max window mean RTT (ms)')
    plt.xticks(rotation=45, ha='right', fontsize=8)
    ax.set_title('Fig. 7  Pilot: highest VoIP application RTT per run vs. SLA thresholds', fontsize=10)
    fig.savefig(os.path.join(OUT, 'fig7_pilot_voip_rtt.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)

    r = 'S4-vM-bI-c2-r5-s1'
    d = glob.glob(os.path.join(ROOT, 'dataset', 'raw', 'pilot', r + '__a1'))[0]
    with open(os.path.join(d, 'run_config.json')) as f:
        t0 = json.load(f)['traffic_start']
    xs = sorted((s['T'] - t0, s['label_meta']['goodput_mbit'], s['label']) for s in S
                if s['run_id'] == r and s['app_class'] == 'bulk')
    sched = json.load(open(os.path.join(d, 'gt_scenario', 'schedule.json')))
    fig, ax = plt.subplots(figsize=(9, 3.4))
    ax.plot([x[0] for x in xs], [x[1] for x in xs], color='#2a6fdb', lw=1.3, label='receiver goodput, next 5 s (Mbit/s)')
    ax.scatter([x[0] for x in xs if x[2]], [x[1] for x in xs if x[2]], color='#c0392b', s=12, zorder=3,
               label='label = 1 (violation)')
    ax.axhline(4.5, color='#c0392b', ls='--', lw=1)
    ax.text(12, 4.6, '0.9 x demand (5 Mbit/s)', fontsize=8, color='#c0392b')
    ax2 = ax.twinx()
    cl = [(t, p['fraction'] * 20) for t, a, p in sched if a == 'cross_load']
    tt, rr = [0], [0]
    for t, v_ in cl:
        tt += [t, t]
        rr += [rr[-1], v_]
    tt.append(180)
    rr.append(rr[-1])
    ax2.plot(tt, rr, color='#e07b00', lw=1, ls=':', label='cross-traffic (Mbit/s)')
    ax2.set_ylabel('cross-traffic Mbit/s', color='#e07b00')
    ax.set_xlabel('seconds since traffic start')
    ax.set_ylabel('Mbit/s')
    ax.legend(fontsize=7, loc='lower left')
    ax.set_title('Fig. 8  Pilot run S4-vM-bI: Internet-like congestion drives Bulk goodput below the SLA', fontsize=10)
    fig.savefig(os.path.join(OUT, 'fig8_pilot_bulk_timeseries.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


V2 = os.path.join(ROOT, 'dataset', 'processed', 'ds-5392efc0eb88-h5')


def v2_charts():
    import collections
    with gzip.open(os.path.join(V2, 'samples.jsonl.gz'), 'rt') as f:
        S = [json.loads(l) for l in f]
    meta = json.load(open(os.path.join(V2, 'metadata.json')))
    start = {r['run_id']: json.load(open(os.path.join(ROOT, r['dir'], 'run_config.json')))['traffic_start']
             for r in meta['runs']}
    # Fig. 9: independent positive target episodes per combination and split
    ev = collections.defaultdict(list)
    for s in S:
        ev[(s['run_id'], s['event_group'], s['app_class'])].append(s)
    pos = collections.Counter()
    for ss in ev.values():
        x = ss[0]
        if x['is_target_class'] and x['episode_kind'] not in ('none', 'baseline') and any(t['label'] for t in ss):
            pos[('%s/%s' % (x['app_class'], x['underlay']), x['split'])] += 1
    combos = ['voip/M', 'voip/I', 'voip/L', 'bulk/M', 'bulk/I', 'bulk/L']
    fig, ax = plt.subplots(figsize=(9, 3.6))
    for k, (sp, c) in enumerate((('train', '#2a6fdb'), ('validation', '#e07b00'), ('test', '#2e9e5b'))):
        xs = [i + (k - 1) * 0.27 for i in range(len(combos))]
        v = [pos[(cb, sp)] for cb in combos]
        ax.bar(xs, v, 0.27, color=c, label=sp)
        for x_, y_ in zip(xs, v):
            ax.text(x_, y_ + 0.2, str(y_), ha='center', fontsize=8, color='#c0392b' if y_ <= 1 else '#333')
    ax.set_xticks(range(len(combos)))
    ax.set_xticklabels(combos)
    ax.set_ylabel('positive episodes')
    ax.legend(fontsize=8)
    ax.set_title('Fig. 9  Dataset v2: independent positive target episodes per class/underlay and split', fontsize=10)
    fig.savefig(os.path.join(OUT, 'fig9_v2_positive_episodes.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)
    # Fig. 10: positive rate by time-in-run (same schedule in every run -> timing features act as a clock)
    n, p = collections.Counter(), collections.Counter()
    for s in S:
        o = int(s['T'] - start[s['run_id']])
        n[o] += 1
        p[o] += s['label']
    xs = sorted(n)
    fig, ax = plt.subplots(figsize=(9, 3.2))
    for a_, b_ in ((20, 35), (45, 60), (70, 85)):
        ax.axvspan(a_, b_, color='#e07b00', alpha=0.15, lw=0)
    ax.plot(xs, [p[x] / n[x] for x in xs], color='#c0392b', lw=1.5)
    ax.set_xlabel('seconds since traffic start (decision time T); shaded = impairment episodes in every run')
    ax.set_ylabel('positive rate')
    ax.set_title('Fig. 10  Positive rate depends on time-in-run alone: c_seconds_since_policy_change = time + 8-9 s',
                 fontsize=10)
    fig.savefig(os.path.join(OUT, 'fig10_v2_schedule_clock.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    topology()
    roadmap()
    dataflow()
    gates()
    episodes()
    pilot_charts()
    v2_charts()
    print(sorted(os.listdir(OUT)))
