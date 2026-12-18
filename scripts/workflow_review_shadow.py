"""Read-only classifier. Only descriptive names of existing steps can change."""
import re
import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

PATH = re.compile(r"\.github/workflows/[A-Za-z0-9_-]+\.ya?ml")
STEP = re.compile(rb"( +)- name: ([A-Za-z][A-Za-z0-9 _-]{0,79})\n")
RESERVED = {b"true", b"false", b"null", b"yes", b"no", b"on", b"off", b"y", b"n"}


def step_name_lines(raw):
    root = yaml.compose(raw.decode("utf-8", errors="strict"), Loader=yaml.SafeLoader)
    seen = set()

    def audit(node):
        if id(node) in seen:
            raise ValueError("YAML alias")
        seen.add(id(node))
        if isinstance(node, SequenceNode):
            for child in node.value:
                audit(child)
        elif isinstance(node, MappingNode):
            names = set()
            for key, val in node.value:
                if not isinstance(key, ScalarNode) or key.value in names or key.value == "<<":
                    raise ValueError("ambiguous YAML")
                names.add(key.value)
                audit(key)
                audit(val)

    def get(node, key):
        if isinstance(node, MappingNode):
            return next((v for k, v in node.value if k.value == key), None)

    audit(root)
    result = set()
    jobs = get(root, "jobs")
    if not isinstance(jobs, MappingNode):
        return result
    for _, job in jobs.value:
        steps = get(job, "steps")
        if isinstance(steps, SequenceNode):
            for step in steps.value:
                name = get(step, "name")
                if isinstance(name, ScalarNode) and name.tag == "tag:yaml.org,2002:str":
                    result.add(name.start_mark.line)
    return result


def classify(files, allowed_paths):
    """Inputs: [(path, status, base_bytes, head_bytes)], from pinned Git objects."""
    if not files or len(files) > 3 or len({row[0] for row in files}) != len(files):
        return "manual"
    changes = 0
    for path, status, old, new in files:
        if status != "modified" or path not in allowed_paths or not PATH.fullmatch(path):
            return "manual"
        if any(type(b) is not bytes or len(b) > 65536
               or b"\r" in b or b"\x00" in b for b in (old, new)):
            return "manual"
        x, y = old.splitlines(keepends=True), new.splitlines(keepends=True)
        if len(x) != len(y):
            return "manual"
        try:
            old_steps, new_steps = step_name_lines(old), step_name_lines(new)
        except (yaml.YAMLError, ValueError, RecursionError):
            return "manual"
        count = 0
        for index, (a, b) in enumerate(zip(x, y, strict=True)):
            if a == b:
                continue
            m, n = STEP.fullmatch(a), STEP.fullmatch(b)
            if (index not in old_steps or index not in new_steps or not m or not n
                    or m[1] != n[1] or {m[2].strip().lower(), n[2].strip().lower()} & RESERVED):
                return "manual"
            count += 1
        if not count:
            return "manual"
        changes += count
    return "metadata-only" if changes <= 8 else "manual"
