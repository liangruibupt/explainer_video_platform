import json
import threading

from app import media


def test_write_json_never_exposes_partial_file(tmp_path):
    p = tmp_path / "state.json"
    media.write_json(p, {"n": 0})
    stop = threading.Event()
    bad = []

    def reader():
        while not stop.is_set():
            try:
                json.loads(p.read_text())
            except ValueError as e:
                bad.append(str(e))

    t = threading.Thread(target=reader)
    t.start()
    try:
        for i in range(3000):
            media.write_json(p, {"n": i, "pad": "x" * 20000})
    finally:
        stop.set()
        t.join()
    assert bad == []
    assert [f.name for f in tmp_path.iterdir()] == ["state.json"]


def test_store_state_and_req_use_atomic_helper(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "DATA", tmp_path)
    calls = []
    real = media.write_json
    monkeypatch.setattr(media, "write_json", lambda p, o: (calls.append(p.name), real(p, o)))
    st = media.Store("videos", lambda req, on_wait: ([("0.mp4", b"x")], {}))
    st.root = tmp_path / "videos"
    st.root.mkdir()
    st.create("a", {"prompt": "p"})
    assert "req.json" in calls and "state.json" in calls
