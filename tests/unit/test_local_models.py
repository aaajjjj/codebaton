"""Local model safety: memory estimate, verdicts, install flow (no real downloads)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_router import local_models as lm
from agent_router.cli import app


def gguf(meta: dict[str, object]) -> bytes:
    """Build a minimal GGUF header with string / uint32 values and one array."""
    out = bytearray(b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, len(meta) + 1))

    def s(text: str) -> bytes:
        raw = text.encode()
        return struct.pack("<Q", len(raw)) + raw

    for key, value in meta.items():
        out += s(key)
        if isinstance(value, str):
            out += struct.pack("<I", 8) + s(value)
        else:
            out += struct.pack("<I", 4) + struct.pack("<I", int(value))  # type: ignore[call-overload]
    out += s("tokenizer.tokens") + struct.pack("<I", 9) + struct.pack("<IQ", 8, 2) + s("a") + s("b")
    return bytes(out)


QWEN_LIKE = {
    "general.architecture": "qwen3",
    "qwen3.context_length": 262144,
    "qwen3.block_count": 36,
    "qwen3.attention.head_count": 32,
    "qwen3.attention.head_count_kv": 8,
    "qwen3.attention.key_length": 128,
    "qwen3.attention.value_length": 128,
}


def test_parse_header_and_kv_cache() -> None:
    meta = lm.parse_gguf_header(gguf(QWEN_LIKE))
    assert meta["qwen3.context_length"] == 262144 and meta["tokenizer.tokens"] is None
    kv = lm.kv_cache_gb(meta, 65536)
    assert kv is not None and kv == pytest.approx(65536 * 36 * 8 * 256 * 1.0625 / 1e9)
    with pytest.raises(ValueError):
        lm.parse_gguf_header(b"nope")


def test_kv_falls_back_to_width_over_heads_and_gives_up_on_unknowns() -> None:
    meta = {
        "general.architecture": "x",
        "x.block_count": 2,
        "x.attention.head_count_kv": 2,
        "x.attention.head_count": 4,
        "x.embedding_length": 512,
    }
    assert lm.kv_cache_gb(meta, 1000) == pytest.approx(1000 * 2 * 2 * 256 * 1.0625 / 1e9)
    assert lm.kv_cache_gb({"general.architecture": "x"}, 1000) is None


def test_vm_stat_parsing() -> None:
    text = (
        "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
        "Pages free:            100000.\nPages active:  5.\n"
        "Pages inactive:        50000.\nPages speculative:     10000.\n"
        "Pages purgeable:       2000.\n"
    )
    assert lm.parse_vm_stat(text) == pytest.approx(162000 * 16384 / 1024**3)
    assert lm.parse_vm_stat("garbage") is None


@pytest.mark.parametrize(
    ("need", "free", "level"),
    [(5, 10, "ok"), (5, 3, "tight"), (10, 12, "tight"), (16.5, 15, "too_big")],
)
def test_assess_levels(need: float, free: float, level: str) -> None:
    verdict = lm.assess(need, 18, free)
    assert verdict.level == level
    assert f"{need:.1f} GB" in verdict.summary() and "18 GB total" in verdict.summary()


def test_gpt_oss_like_model_is_too_big_for_18gb() -> None:
    # What froze the Mac: 13.8 GB weights + 1.7 GB context + overhead on an 18 GB machine.
    assert lm.assess(16.5, 18, 9).level == "too_big"


def test_variant_name_and_modelfile() -> None:
    assert lm.agent_variant_name("qwen3:4b") == "qwen3-4b-agent:latest"
    assert lm.agent_variant_name("me/coder:latest") == "me-coder-agent:latest"
    assert lm.modelfile("qwen3:4b") == "FROM qwen3:4b\nPARAMETER num_ctx 65536\n"


def test_set_router_model_variants(tmp_path: Path) -> None:
    cfg = tmp_path / "router.yaml"
    cfg.write_text(
        "providers: []\nollama:   # local\n  enabled: true\n  # model: old\ngit_checkpoint: true\n",
        encoding="utf-8",
    )
    lm.set_router_model(cfg, "qwen3-4b-agent:latest")
    text = cfg.read_text(encoding="utf-8")
    assert "  model: qwen3-4b-agent:latest" in text and "# model: old" not in text
    assert text.endswith("git_checkpoint: true\n")

    cfg.write_text("ollama:\n  enabled: true\nother: 1\n", encoding="utf-8")
    lm.set_router_model(cfg, "m:latest")
    assert cfg.read_text(encoding="utf-8").splitlines()[1].startswith("  model: m:latest")

    cfg.write_text("providers: []\n", encoding="utf-8")
    lm.set_router_model(cfg, "m:latest")
    assert "ollama:\n  enabled: true\n  model: m:latest" in cfg.read_text(encoding="utf-8")


def test_estimates_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_ROUTER_HOME", str(tmp_path))
    est = lm.ModelEstimate("qwen3:4b", 2.5, 262144, 2.5, 5.1, 8.6)
    lm.save_estimate("qwen3-4b-agent:latest", est)
    assert lm.load_estimate("qwen3-4b-agent:latest") == est
    assert lm.load_estimate("qwen3-4b-agent") == est
    assert lm.load_estimate("unknown") is None


# --- install-model command -----------------------------------------------------------------


@pytest.fixture
def fake_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    monkeypatch.setenv("AGENT_ROUTER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr("agent_router.cli.shutil.which", lambda b: f"/bin/{b}")
    monkeypatch.setattr("agent_router.cli.total_memory_gb", lambda: 18.0)
    monkeypatch.setattr("agent_router.cli.free_memory_gb", lambda: 9.0)
    calls: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = ""
        stderr = ""

    monkeypatch.setattr(
        "agent_router.cli.subprocess.run", lambda argv, **kw: calls.append(argv) or Done()
    )
    return calls


def test_install_shows_memory_and_asks_before_downloading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_machine: list[list[str]]
) -> None:
    monkeypatch.setattr(
        "agent_router.cli.registry_estimate",
        lambda name: lm.ModelEstimate(name, 2.5, 262144, 2.5, 5.1, 8.6),
    )
    (tmp_path / "router.yaml").write_text("ollama:\n  enabled: true\n", encoding="utf-8")

    declined = CliRunner().invoke(
        app, ["install-model", "qwen3:4b", "--repo", str(tmp_path)], input="n\n"
    )
    assert declined.exit_code == 0
    out = declined.output
    assert "download size:    2.5 GB" in out and "memory needed:    ~8.6 GB" in out
    assert "18 GB total, 9.0 GB free right now" in out and "fits comfortably" in out
    assert "Nothing was downloaded" in out and fake_machine == []

    accepted = CliRunner().invoke(
        app, ["install-model", "qwen3:4b", "--repo", str(tmp_path)], input="y\n"
    )
    assert accepted.exit_code == 0, accepted.output
    assert fake_machine[0] == ["ollama", "pull", "qwen3:4b"]
    assert fake_machine[1][:3] == ["ollama", "create", "qwen3-4b-agent:latest"]
    assert "model: qwen3-4b-agent:latest" in (tmp_path / "router.yaml").read_text("utf-8")
    assert lm.load_estimate("qwen3-4b-agent:latest") is not None


def test_install_too_big_defaults_to_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_machine: list[list[str]]
) -> None:
    monkeypatch.setattr(
        "agent_router.cli.registry_estimate",
        lambda name: lm.ModelEstimate(name, 13.8, 131072, 13.8, 1.7, 16.5),
    )
    result = CliRunner().invoke(
        app, ["install-model", "gpt-oss:20b", "--repo", str(tmp_path)], input="\n"
    )
    assert "too big: your Mac may freeze" in result.output
    assert fake_machine == []  # Enter = No


def test_install_rejects_models_with_too_small_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_machine: list[list[str]]
) -> None:
    monkeypatch.setattr(
        "agent_router.cli.registry_estimate",
        lambda name: lm.ModelEstimate(name, 5.2, 40960, 5.2, 2.0, 8.2),
    )
    result = CliRunner().invoke(app, ["install-model", "qwen3:8b", "--repo", str(tmp_path)])
    assert result.exit_code == 2 and "40,960 tokens" in result.output and fake_machine == []


NEEDS = {
    "qwen3-coder:30b": 23.0,
    "devstral:24b": 21.0,
    "gpt-oss:20b": 16.5,
    "qwen3:4b": 8.6,
    "granite4:3b": 5.6,
}


def fake_estimate(name: str) -> lm.ModelEstimate:
    need = NEEDS[name]
    return lm.ModelEstimate(name, round(need * 0.6, 1), 131072, 1, 1, need)


@pytest.mark.parametrize(
    ("total", "recommended"),
    [(18, "qwen3:4b"), (64, "qwen3-coder:30b"), (36, "gpt-oss:20b"), (8, "granite4:3b")],
)
def test_choices_recommend_strongest_that_fits(total: float, recommended: str) -> None:
    rows = lm.choices(total, estimator=fake_estimate)
    assert [r.name for r in rows if r.recommended] == [recommended]
    assert [r.name for r in rows] == [name for name, _ in lm.CANDIDATES]


def test_choices_survive_lookup_failures() -> None:
    def broken(name: str) -> lm.ModelEstimate:
        if name == "devstral:24b":
            raise OSError("offline")
        return fake_estimate(name)

    rows = {r.name: r for r in lm.choices(18, estimator=broken)}
    assert rows["devstral:24b"].fit == "unknown" and rows["devstral:24b"].estimate is None
    assert rows["qwen3:4b"].recommended


def test_install_without_name_shows_list_and_uses_choice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_machine: list[list[str]]
) -> None:
    monkeypatch.setattr(
        "agent_router.cli.choices", lambda total: lm.choices(total, estimator=fake_estimate)
    )
    monkeypatch.setattr("agent_router.cli.registry_estimate", fake_estimate)
    # Enter = recommended (qwen3:4b on 18 GB), then "n" = don't download.
    result = CliRunner().invoke(app, ["install-model", "--repo", str(tmp_path)], input="\nn\n")
    out = result.output
    assert "Your Mac: 18 GB total, 9.0 GB free right now" in out
    assert "qwen3:4b" in out and "<- recommended" in out and "too big for this Mac" in out
    assert "or type any Ollama model name" in out
    assert "model:            qwen3:4b" in out and fake_machine == []
    typed = CliRunner().invoke(
        app, ["install-model", "--repo", str(tmp_path)], input="granite4:3b\nn\n"
    )
    assert "model:            granite4:3b" in typed.output


def test_installed_models_read_from_disk(tmp_path: Path) -> None:
    for parts in [
        ("registry.ollama.ai", "library", "llama3.2", "1b"),
        ("registry.ollama.ai", "library", "llama3.2-1b-agent", "latest"),
        ("registry.ollama.ai", "someone", "coder", "7b"),
    ]:
        f = tmp_path.joinpath("manifests", *parts)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("{}", encoding="utf-8")
    assert sorted(lm.installed_models(tmp_path)) == [
        "llama3.2-1b-agent:latest",
        "llama3.2:1b",
        "someone/coder:7b",
    ]
    assert lm.installed_models(tmp_path / "missing") == []


def test_server_not_started_when_already_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lm, "ollama_running", lambda timeout=1.0: True)
    assert lm.start_ollama_server(tmp_path / "log") is None
    lm.stop_ollama_server(None)  # no-op


def test_server_started_and_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = {"up": False, "terminated": False}

    class FakeProc:
        def poll(self) -> int | None:
            return 0 if state["terminated"] else None

        def terminate(self) -> None:
            state["terminated"] = True

        def wait(self, timeout: float) -> int:
            return 0

    def fake_popen(argv: list[str], **kw: object) -> FakeProc:
        assert argv == ["ollama", "serve"]
        assert kw["env"]["OLLAMA_KV_CACHE_TYPE"] == "q8_0"  # type: ignore[index]
        state["up"] = True
        return FakeProc()

    monkeypatch.setattr(lm, "ollama_running", lambda timeout=1.0: state["up"])
    monkeypatch.setattr(lm.subprocess, "Popen", fake_popen)
    proc = lm.start_ollama_server(tmp_path / "log")
    assert proc is not None
    lm.stop_ollama_server(proc)  # type: ignore[arg-type]
    assert state["terminated"]


def test_installed_models_include_manifests_v2_symlinks(tmp_path: Path) -> None:
    blob = tmp_path / "blobs" / "sha256-abc"
    blob.parent.mkdir(parents=True)
    blob.write_text("{}", encoding="utf-8")
    link = tmp_path / "manifests-v2" / "ollama.com" / "library" / "llama3.2-1b-agent" / "latest"
    link.parent.mkdir(parents=True)
    link.symlink_to("../../../../blobs/sha256-abc")
    assert lm.installed_models(tmp_path) == ["llama3.2-1b-agent:latest"]
