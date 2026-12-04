"""Integration checks against a running local instance."""
import base64
import io
import json
import sys
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
OPENER = build_opener(ProxyHandler({}))


def request(path, data=None, headers=None, expected=200, raw=False, body=None, method=None):
    extras = headers or {}
    if data is not None:
        data = json.dumps(data).encode("utf-8")
        extras = {**extras, "Content-Type": "application/json"}
    req = Request(BASE+path, data=body if body is not None else data, headers=extras, method=method)
    try:
        response = OPENER.open(req, timeout=15)
    except HTTPError as error:
        response = error
    with response:
        body = response.read()
        assert response.status == expected, (path, response.status, body[:500])
        return body if raw else json.loads(body)


def wait(job, terminal):
    for _ in range(120):
        current = request("/api/jobs/" + job["id"])
        if current["status"] in {"completed", "failed", "cancelled"}:
            assert current["status"] == terminal, current
            return current
        time.sleep(.2)
    raise RuntimeError("Timed out polling " + job["id"])


def main():
    assert request("/api/health")["service"] == "arkus-video"
    assert len(request("/api/templates")) == 6
    assert request("/api/hardware")["ffmpeg"]
    assert request("/api/assets")
    picture = (ROOT/"assets"/"art"/"kite"/"lift.png").read_bytes()
    upload_route = "/api/assets/upload?" + urlencode({"filename":"Layang-layang untuk adegan.png","tags":"angin layang"})
    uploaded = request(upload_route, headers={"Content-Type":"application/octet-stream"}, body=picture, expected=201)
    assert uploaded["type"] == "image" and uploaded["tags"] == "angin layang"
    query = urlencode({"src":uploaded["src"]})
    assert request("/api/assets/thumbnail?"+query, raw=True)[:2] == b"\xff\xd8"
    assert request("/api/assets/preview?"+query, headers={"Range":"bytes=0-7"}, expected=206, raw=True) == picture[:8]
    assert any(row["src"] == uploaded["src"] for row in request("/api/assets"))
    assert request(upload_route, headers={"Content-Type":"application/octet-stream"},
                   body=b"invalid media", expected=422)["error"]["code"] == "invalid_asset"
    assert request("/api/openapi.json")["openapi"] == "3.1.0"
    assert request("/api/project.schema.json")["$schema"].endswith("schema")
    assert len(request("/api/benchmark")["runs"]) >= 30
    assert len(request("/api/benchmark/native")["runs"]) >= 30
    imported = request("/api/script/import", {"text":"# Uji format\n\n## Pembuka\n\nTeks narasi pendek.",
                                              "layout":"portrait","voice":"none"})["result"]
    assert imported["project"]["resolution"] == {"width":1080,"height":1920}
    assert imported["project"]["scenes"][0]["name"] == "Pembuka"
    assert request("/api/validate", imported["project"])["ok"]
    assert request("/api/script/import", {"text":"", "voice":"none"}, expected=422)["error"]["code"] == "invalid_script"
    document = io.BytesIO()
    with zipfile.ZipFile(document, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:body><w:p><w:r><w:t>Narasi dari Word.</w:t></w:r></w:p></w:body></w:document>')
    word = request("/api/script/import", {"docx":base64.b64encode(document.getvalue()).decode("ascii"),
                                          "filename":"Naskah Word.docx","voice":"none"})["result"]
    assert word["project"]["project"] == "Naskah Word"
    assert any(layer.get("content") == "Narasi dari Word." for layer in word["project"]["scenes"][0]["layers"])
    kite_script = (ROOT/"projects-example"/"naskah-layang-layang.md").read_text(encoding="utf-8")
    kite = request("/api/script/import", {"text":kite_script,"voice":"none"})["result"]
    assert kite["visual_scenes"] == 4
    assert [next(layer["src"] for layer in scene["layers"] if layer["type"] == "image")
            for scene in kite["project"]["scenes"]] == [
                f"art/kite/{stage}.png" for stage in ("intro", "lift", "control", "summary")]
    assert request("/api/validate", kite["project"])["ok"]
    project = json.loads((ROOT/"demos"/"01-brand.json").read_text(encoding="utf-8"))
    assert request("/api/validate", project)["result"]["frames"] == 600
    assert request("/api/projects", project, expected=201)["id"]
    bad = {**project, "unexpected": "invalid"}
    assert request("/api/validate", bad, expected=422)["error"]["location"] == "$.unexpected"
    invalid_asset = {**project, "duration":5, "scenes": [{"duration":5, "layers":[
        {"type":"image","src":"../01-brand.json","width":1,"height":1}]}]}
    assert request("/api/validate", invalid_asset, expected=422)["error"]["code"] == "invalid_asset"
    assert request("/api/health", headers={"Origin":"https://invalid.example"}, expected=403)["error"]
    first = request("/api/render?preview=1", project, expected=202)
    second = request("/api/render", project, expected=202)
    request("/api/jobs/" + second["id"] + "/cancel", {}, expected=202)
    complete = wait(first, "completed")
    assert complete["progress"] == 100
    wait(second, "cancelled")
    output = "/api/jobs/" + first["id"] + "/output"
    assert len(request(output, headers={"Range":"bytes=0-127"}, expected=206, raw=True)) == 128
    assert request(output+"?download=1", raw=True)[4:8] == b"ftyp"
    assert request(output, headers={"Range":"bytes=999999999-"}, expected=416, raw=True) == b""
    assert request("/api/jobs")
    assert "voices" in request("/api/capabilities")
    saved_id = request("/api/projects", project, expected=201)["id"]
    assert any(row["id"] == saved_id for row in request("/api/projects"))
    assert request("/api/projects/" + saved_id)["project"] == project["project"]
    assert request("/api/projects/" + saved_id, method="DELETE")["ok"]
    frame_png = request("/api/preview/frame?t=0.5", project, raw=True)
    assert frame_png[:8] == b"\x89PNG\r\n\x1a\n"
    script_job = request("/api/script/jobs", {"text":"# Async\n\n## S1\n\nTeks async.", "voice":"none"}, expected=202)
    for _ in range(40):
        sj = request("/api/script/jobs/" + script_job["id"])
        if sj["status"] == "completed":
            break
        time.sleep(.1)
    assert sj["status"] == "completed" and sj["result"]["project"]["project"] == "Async"
    assert request("/api/assets?" + query, method="DELETE")["ok"]
    assert request("/api/jobs/" + first["id"], method="DELETE")["ok"]
    assert request("/api/jobs/" + second["id"], method="DELETE")["ok"]
    print("PASS · health, capabilities, templates, hardware, assets, schema, Markdown and DOCX import, async script jobs, "
          "frame preview, projects CRUD, validation, storage, origin, render, progress, cancellation, byte ranges, download, history, benchmark", flush=True)


if __name__ == "__main__":
    main()
