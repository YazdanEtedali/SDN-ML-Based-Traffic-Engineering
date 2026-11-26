#!/usr/bin/python3
"""Package one built dataset for Google Colab (no root; read-only on the dataset).

Bundle contents (zip, ~3.5 MB):
  samples.jsonl.gz, splits.json, metadata.json, missing_report.json   copied unchanged from the dataset
  run_info.json      per run: traffic_start, episode schedule, assignment, demand, family, seed, split
                     (from each run's run_config.json; used only for analysis, never as model input)
  feature_schema.json  feature definitions and FEATURE_DEFINITIONS_VERSION from dataset/ds_schema.py
  bundle_manifest.json sha256 of every file above, plus the decompressed samples content hash

  python3 -B ml/make_colab_bundle.py [dataset_id]
"""

import gzip
import hashlib
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'dataset'))
import ds_schema as S  # noqa: E402

COPY = ('samples.jsonl.gz', 'splits.json', 'metadata.json', 'missing_report.json')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    ds_id = sys.argv[1] if len(sys.argv) > 1 else 'ds-5392efc0eb88-h5'
    ds = os.path.join(ROOT, 'dataset', 'processed', ds_id)
    meta = json.load(open(os.path.join(ds, 'metadata.json')))
    files = {n: open(os.path.join(ds, n), 'rb').read() for n in COPY}
    run_info = {}
    for r in meta['runs']:
        rc = json.load(open(os.path.join(ROOT, r['dir'], 'run_config.json')))
        run_info[r['run_id']] = {k: rc.get(k) for k in ('traffic_start', 'traffic_end', 'duration_s', 'episodes',
                                                         'assignment', 'demand', 'scenario_family', 'seed', 'target')}
        run_info[r['run_id']]['split'] = r['split']
    files['run_info.json'] = json.dumps(run_info, indent=1, sort_keys=True).encode()
    files['feature_schema.json'] = json.dumps({'feature_definitions_version': S.FEATURE_DEFINITIONS_VERSION,
                                               'schema_version': S.SCHEMA_VERSION, 'features': S.FEATURES},
                                              indent=1).encode()
    manifest = {'dataset_id': ds_id, 'files': {n: sha(b) for n, b in files.items()},
                'samples_content_sha256': sha(gzip.decompress(files['samples.jsonl.gz']))}
    files['bundle_manifest.json'] = json.dumps(manifest, indent=1, sort_keys=True).encode()
    out = os.path.join(ROOT, 'ml', 'colab_bundle_%s.zip' % ds_id)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(files):
            z.writestr('%s/%s' % (ds_id, n), files[n])
    print('written %s (%d bytes)' % (out, os.path.getsize(out)))
    print(json.dumps(manifest, indent=1))


if __name__ == '__main__':
    main()
