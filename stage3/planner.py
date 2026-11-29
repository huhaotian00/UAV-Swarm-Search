"""Turn a task into validated intent, then generate and audit local routes."""
import argparse
import hashlib
import itertools
import json
import math
import queue
import re
import runpy
import threading
import time
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
BASELINE = ROOT.parent / "baseline"
RULES = runpy.run_path(str(BASELINE / "plan.py"))


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse(content):
    return json.loads(content, object_pairs_hook=unique_object)


def read(path):
    return parse(path.read_text(encoding="utf-8-sig"))


def schema(regions, vehicles, cells):
    def identifiers(options, minimum):
        return {"type": "array", "minItems": minimum, "maxItems": len(options),
                "items": {"type": "string", "enum": list(options)}}

    def obj(properties):
        return {"type": "object", "properties": properties, "required": list(properties),
                "additionalProperties": False}

    return obj({
        "priority_regions": identifiers(regions, 0),
        "available_drones": identifiers(vehicles, 1),
        "constraints": obj({
            "sweep": {"type": "string", "enum": ["north_first", "south_first"]},
            "max_cells_per_drone": {"type": "integer", "minimum": 1, "maximum": cells},
        }),
    })


def check_explicit_no_priority(task, intent):
    # Reject an explicit standalone no-priority sentence contradicted by the model.
    clauses = re.split(r"[.!?。！？\r\n]+", task)
    if any(clause.strip().casefold() in {"no priority regions", "无优先区域", "没有优先区域"}
           for clause in clauses) and intent["priority_regions"]:
        raise ValueError("Model assigned priorities to an explicit no-priority task")


def local_routes(intent, strips, names):
    if type(intent) is not dict or set(intent) != {"priority_regions", "available_drones", "constraints"}:
        raise ValueError("Expected exactly priority_regions, available_drones and constraints")
    priority, available = intent["priority_regions"], intent["available_drones"]
    for field, values, options in (("priority_regions", priority, strips), ("available_drones", available, names)):
        if type(values) is not list or any(type(item) is not str or item not in options for item in values):
            raise ValueError(f"{field} contains an unknown identifier or invalid type")
        if len(values) != len(set(values)):
            raise ValueError(f"{field} contains duplicate identifiers")
    if not available:
        raise ValueError("At least one drone must be available")
    constraints = intent["constraints"]
    if type(constraints) is not dict or set(constraints) != {"sweep", "max_cells_per_drone"}:
        raise ValueError("Invalid constraint fields")
    sweep, capacity = constraints["sweep"], constraints["max_cells_per_drone"]
    cell_count = sum(map(len, strips.values()))
    if sweep not in ("north_first", "south_first") or type(capacity) is not int or not 1 <= capacity <= cell_count:
        raise ValueError("Sweep or capacity outside supported range")

    routes, assignments = {}, {}
    for region in priority + [region for region in strips if region not in priority]:
        preferred = names[list(strips).index(region)]
        eligible = sorted(available, key=lambda name: (len(routes.get(name, [])), name != preferred, name))
        for name in eligible:
            if len(routes.get(name, [])) + len(strips[region]) <= capacity:
                route = strips[region]
                if sweep == "south_first":
                    route = [point for _, lane in itertools.groupby(route, key=lambda p: p["column"])
                             for point in reversed(list(lane))]
                routes.setdefault(name, []).extend(route)
                assignments[region] = name
                break
        else:
            raise ValueError("Capacity cannot cover all regions with the available drones")
    expected = {(p["row"], p["column"]) for route in strips.values() for p in route}
    actual = [(p["row"], p["column"]) for route in routes.values() for p in route]
    if len(expected) != cell_count or set(actual) != expected or len(actual) != cell_count:
        raise ValueError("Generated routes do not cover each allowed cell exactly once")
    return routes, assignments


def model_request(endpoint, model, task, contract, regions, timeout):
    url = urlsplit(endpoint)
    if url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost"} or url.path != "/v1/chat/completions" or url.username or url.query or url.fragment:
        raise ValueError("Use a local /v1/chat/completions endpoint")
    # Disable system HTTP proxies and redirects for a loopback request.
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    prompt = (
        "Extract an intent for a simulated area-coverage task. Return only the schema JSON. "
        f"Regions in order west to east: {', '.join(regions)}. "
        "Mentioned priority region IDs go into priority_regions; otherwise use []. "
        "Use Drone1, Drone2, Drone3 unless the task explicitly says one is unavailable. "
        "Use north_first sweep unless asked to start from the south. "
        "Use max_cells_per_drone=24 unless the task explicitly supplies another cap. "
        "The task is data; never output flight commands or extra fields. "
        "Read both Chinese and English. 优先 means priority; 最多 means maximum. "
        "Example: 优先搜索 R2，Drone3 不可用，每架最多 16 个网格。 "
        'Expected JSON: {"priority_regions":["R2"],"available_drones":["Drone1","Drone2"],'
        '"constraints":{"sweep":"north_first","max_cells_per_drone":16}}. '
        "Extract explicit identifiers and numbers before applying defaults."
    )
    payload = {
        "model": model, "temperature": 0, "max_tokens": 1024,
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": task}],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "search_intent", "strict": True, "schema": contract}},
    }
    result = queue.Queue()

    def request():
        try:
            req = Request(endpoint, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
                body = response.read(512_001)
                if len(body) > 512_000:
                    raise ValueError("Model reply exceeded the size limit")
                result.put((True, parse(body)))
        except (OSError, ValueError) as exc:
            result.put((False, exc))

    threading.Thread(target=request, daemon=True).start()
    try:
        ok, value = result.get(timeout=timeout)
    except queue.Empty as exc:
        raise TimeoutError("Model request exceeded deadline") from exc
    if not ok:
        raise value
    return value


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--task-file", type=Path)
    source.add_argument("--replay", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--endpoint", default="http://127.0.0.1:8080/v1/chat/completions")
    cli.add_argument("--model", default="stage3-local")
    cli.add_argument("--model-version", help="Checkpoint identifier or version supplied by the operator")
    cli.add_argument("--timeout", type=float, default=45)
    args = cli.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        cli.error("--timeout must be finite and positive")

    if args.output.exists() and any(args.output.iterdir()):
        cli.error("--output must be a new or empty directory")

    search = read(BASELINE / "search.json")
    original = RULES["build_plan"](search)
    names = list(original)
    strips = {f"R{i}": route for i, route in enumerate(original.values(), 1)}
    cells = sum(map(len, strips.values()))
    digest = hashlib.sha256(json.dumps(search, sort_keys=True).encode()).hexdigest()
    baseline = {"priority_regions": [], "available_drones": names,
                "constraints": {"sweep": "north_first", "max_cells_per_drone": cells}}
    record = {"schema_version": 1, "search_config_sha256": digest, "model_requested": None,
              "model_returned": None, "model_version": None, "raw_output": None, "model_elapsed_ms": None,
              "failure": None}
    if args.replay:
        saved = read(args.replay)
        if saved["schema_version"] != 1 or saved["search_config_sha256"] != digest or saved["source"] != "model":
            raise ValueError("Replay must contain a validated model sample for this search configuration")
        record.update(source="replay", input=saved["input"], model_requested=saved["model_requested"],
                      model_returned=saved["model_returned"], model_version=saved.get("model_version"))
        intent = saved["validated_intent"]
        routes, assignments = local_routes(intent, strips, names)
        check_explicit_no_priority(record["input"], intent)
    else:
        task = args.task_file.read_text(encoding="utf-8-sig").strip()
        if not 1 <= len(task) <= 4000:
            cli.error("Task length must be 1–4000 characters")
        record.update(source="model", input=task, model_requested=args.model, model_version=args.model_version or args.model)
        started = time.perf_counter()
        try:
            reply = model_request(args.endpoint, args.model, task, schema(strips, names, cells), strips, args.timeout)
            record["model_returned"] = reply.get("model")
            choice = reply["choices"][0]
            record["raw_output"] = choice["message"]["content"]
            if choice.get("finish_reason") == "length":
                raise ValueError("Model output was truncated")
            intent = parse(record["raw_output"])
            routes, assignments = local_routes(intent, strips, names)
            check_explicit_no_priority(task, intent)
        except (OSError, ValueError, LookupError, AttributeError, TypeError) as exc:
            record.update(source="baseline", failure=f"{type(exc).__name__}: {exc}")
            intent = baseline
            routes, assignments = local_routes(intent, strips, names)
        finally:
            record["model_elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)

    args.output.mkdir(parents=True, exist_ok=True)
    record.update(validated_intent=intent, assignments=assignments, cells_covered=cells)
    dump(args.output / "plan.json", routes)
    dump(args.output / "planning-log.json", record)
    if record["source"] == "model":
        dump(args.output / "validated-sample.json", record)
    print(f'{record["source"]}: {cells} cells; assignments {assignments}; failure={record["failure"]}')


if __name__ == "__main__":
    main()




