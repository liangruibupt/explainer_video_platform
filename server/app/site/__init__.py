"""Cinematic 3D Website generator (docs/SITE_CONTRACT.md).

pipeline.py  site jobs under data/sites/<id>/ (part F)
api.py       /api/sites/* and the read-only preview /sites/<id>/<path> (part F)
deploy.py    S3 + CloudFront deployment (part F)
record.py    scroll recording -> MP4 (part F)
assets.py, plan.py, page.py + runtime/, design.py, workers.py, review.py, evaluate.py: parts A-E.

The parts are imported lazily by pipeline.py so each one can be developed and tested alone.
"""
