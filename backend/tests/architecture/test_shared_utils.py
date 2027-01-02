import ast
import json
import sys
from pathlib import Path

import pytest

from gateway import json_input
from gateway.modules.execution import serialization
from gateway.shared.utils.json import json_size, unique_json_object


def test_utils_have_no_application_or_framework_imports() -> None:
    root = Path(__file__).parents[2] / "gateway/shared/utils"
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not node.level, path
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in sys.stdlib_module_names or name.startswith(
                    "gateway.shared.utils."
                ), (path, name)


def test_legacy_exports_and_duplicate_keys() -> None:
    assert json_input.unique_json_object is unique_json_object
    assert serialization.json_size is json_size
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        json.loads('{"nested":{"a":1,"a":2}}', object_pairs_hook=unique_json_object)
    assert json.loads('{"a":1}', object_pairs_hook=unique_json_object) == {"a": 1}


def test_compact_json_size_counts_utf8_bytes() -> None:
    assert json_size(["中文", None, True]) == len('["中文",null,true]'.encode())
