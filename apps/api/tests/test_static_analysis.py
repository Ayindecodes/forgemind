"""Static-analysis rules: each raises on the weakness and not on the nearest
safe form."""

from __future__ import annotations

from pathlib import Path

from forgemind_api.static_analysis import RULES, TOOL, scan_static


def tree(root: Path, files: dict[str, str]) -> Path:
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    return root


def rules_of(root: Path, files: dict[str, str]) -> list[str]:
    found = scan_static(tree(root, files))
    assert found.tool == TOOL
    return [raised.rule for raised in found.raised]


def test_every_rule_is_documented() -> None:
    assert set(RULES) == {
        "shell-command",
        "code-eval",
        "unsafe-deserialize",
        "tls-verify-off",
        "html-assignment",
        "sql-from-text",
    }
    for rule in RULES.values():
        assert rule.claim in {"weakness", "lead"}
        assert rule.detail and rule.remediation and rule.title


def test_shell_command_raises_on_os_system_not_on_argv_subprocess(
    tmp_path: Path,
) -> None:
    weak = rules_of(
        tmp_path / "weak",
        {"run.py": "import os\nos.system('ls')\n"},
    )
    safe = rules_of(
        tmp_path / "safe",
        {"run.py": "import subprocess\nsubprocess.run(['ls'], check=True)\n"},
    )
    assert weak == ["shell-command"]
    assert safe == []


def test_shell_true_is_flagged(tmp_path: Path) -> None:
    found = rules_of(
        tmp_path,
        {"run.py": ("import subprocess\nsubprocess.run('ls', shell=True)\n")},
    )
    assert found == ["shell-command"]


def test_eval_raises_and_literal_does_not(tmp_path: Path) -> None:
    weak = rules_of(tmp_path / "weak", {"x.py": "eval(user)\n"})
    safe = rules_of(tmp_path / "safe", {"x.py": "value = int(user)\n"})
    assert weak == ["code-eval"]
    assert safe == []


def test_pickle_raises_and_json_does_not(tmp_path: Path) -> None:
    weak = rules_of(
        tmp_path / "weak",
        {"x.py": "import pickle\npickle.loads(raw)\n"},
    )
    safe = rules_of(
        tmp_path / "safe",
        {"x.py": "import json\njson.loads(raw)\n"},
    )
    assert weak == ["unsafe-deserialize"]
    assert safe == []


def test_yaml_load_without_safe_loader_raises(tmp_path: Path) -> None:
    weak = rules_of(
        tmp_path / "weak",
        {"x.py": "import yaml\nyaml.load(raw)\n"},
    )
    safe = rules_of(
        tmp_path / "safe",
        {"x.py": "import yaml\nyaml.safe_load(raw)\n"},
    )
    positional = rules_of(
        tmp_path / "positional",
        {"x.py": "import yaml\nyaml.load(raw, yaml.SafeLoader)\n"},
    )
    keyword = rules_of(
        tmp_path / "keyword",
        {"x.py": "import yaml\nyaml.load(raw, Loader=yaml.SafeLoader)\n"},
    )
    assert weak == ["unsafe-deserialize"]
    assert safe == []
    assert positional == []
    assert keyword == []


def test_two_same_calls_in_one_file_are_distinct_findings(tmp_path: Path) -> None:
    found = scan_static(
        tree(
            tmp_path,
            {"run.py": "import os\nos.system('a')\nos.system('b')\n"},
        )
    )
    assert [raised.line for raised in found.raised] == [2, 3]
    assert found.raised[0].identity != found.raised[1].identity


def test_verify_false_raises_and_default_does_not(tmp_path: Path) -> None:
    weak = rules_of(
        tmp_path / "weak",
        {"x.py": "import requests\nrequests.get(url, verify=False)\n"},
    )
    safe = rules_of(
        tmp_path / "safe",
        {"x.py": "import requests\nrequests.get(url, timeout=5)\n"},
    )
    assert weak == ["tls-verify-off"]
    assert safe == []


def test_sql_fstring_raises_and_bound_param_does_not(tmp_path: Path) -> None:
    weak = rules_of(
        tmp_path / "weak",
        {"x.py": "cursor.execute(f\"SELECT * FROM t WHERE id = '{value}'\")\n"},
    )
    safe = rules_of(
        tmp_path / "safe",
        {"x.py": "cursor.execute('SELECT * FROM t WHERE id = %s', (value,))\n"},
    )
    assert weak == ["sql-from-text"]
    assert safe == []


def test_inner_html_raises_and_text_content_does_not(tmp_path: Path) -> None:
    weak = rules_of(
        tmp_path / "weak",
        {"x.ts": "element.innerHTML = userInput;\n"},
    )
    safe = rules_of(
        tmp_path / "safe",
        {"x.ts": "element.textContent = userInput;\n"},
    )
    assert weak == ["html-assignment"]
    assert safe == []


def test_js_eval_and_exec_raise(tmp_path: Path) -> None:
    assert rules_of(tmp_path / "eval", {"a.js": "eval(code);\n"}) == ["code-eval"]
    assert rules_of(
        tmp_path / "exec",
        {"a.js": "const { exec } = require('child_process');\nexec(cmd);\n"},
    ) == ["shell-command"]
    safe_exec = "const { execFile } = require('child_process');\nexecFile(bin);\n"
    assert rules_of(tmp_path / "file", {"a.js": safe_exec}) == []


def test_js_comments_and_strings_do_not_raise(tmp_path: Path) -> None:
    assert (
        rules_of(
            tmp_path / "comment",
            {"a.js": "// eval(code)\nconst x = 'eval(y)';\n/* exec(z) */\n"},
        )
        == []
    )


def test_js_sql_concat_after_string_raises(tmp_path: Path) -> None:
    weak = rules_of(
        tmp_path / "weak",
        {"a.js": 'db.query("SELECT * FROM t WHERE id = " + userId);\n'},
    )
    safe = rules_of(
        tmp_path / "safe",
        {"a.js": "db.query('SELECT * FROM t WHERE id = $1', [userId]);\n"},
    )
    assert weak == ["sql-from-text"]
    assert safe == []


def test_findings_carry_rule_path_and_line(tmp_path: Path) -> None:
    found = scan_static(tree(tmp_path, {"app.py": "import os\n\nos.system('id')\n"}))
    [raised] = found.raised
    assert raised.rule == "shell-command"
    assert raised.path == "app.py"
    assert raised.line == 3
    assert RULES[raised.rule].claim == "weakness"
    assert raised.category == "subprocess"
