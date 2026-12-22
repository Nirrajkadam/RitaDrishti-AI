"""
Unit tests for Snapdragon NPU accelerator module
"""

import pytest
import numpy as np
from backend.app.ml.snapdragon_opt import SnapdragonNPUAccelerator
from backend.app.ml.accelerator import qnn_available, AcceleratorInfo, CPU_EP


def test_snapdragon_npu_inference():
    accelerator = SnapdragonNPUAccelerator()
    dummy_ids = np.ones((1, 128), dtype=np.int64)
    res = accelerator.run_npu_inference(dummy_ids)

    assert "active_provider" in res
    assert "latency_ms" in res
    assert "npu_accelerated" in res
    assert len(res["output_shape"]) >= 1


def test_snapdragon_benchmark():
    accelerator = SnapdragonNPUAccelerator()
    bench = accelerator.benchmark_cpu_vs_npu(iterations=5)

    assert bench["iterations"] == 5
    assert "avg_latency_ms" in bench
    assert "p50_latency_ms" in bench
    assert "active_provider" in bench


def test_accelerator_info_dataclass():
    info = AcceleratorInfo(
        requested="auto",
        active_providers=(CPU_EP,),
        npu_active=False,
        label="CPU",
        note=None
    )
    d = info.as_dict()
    assert d["requested"] == "auto"
    assert d["active_providers"] == [CPU_EP]
    assert d["npu_active"] is False
    assert qnn_available() in [True, False]


def test_accelerator_create_session_modes(tmp_path):
    from backend.app.ml.accelerator import create_session, _qnn_backend, VALID_MODES

    assert "auto" in VALID_MODES
    assert isinstance(_qnn_backend(), str)

    # Invalid mode raises ValueError
    with pytest.raises(ValueError):
        create_session(tmp_path / "dummy.onnx", mode="invalid_mode")

    # mode='npu' when QNN not installed raises RuntimeError
    if not qnn_available():
        with pytest.raises(RuntimeError):
            create_session(tmp_path / "dummy.onnx", mode="npu")


def test_onnx_engine_helpers(tmp_path):
    from backend.app.ml.onnx_engine import _softmax, OnnxReviewEngine

    logits = np.array([[1.0, 2.0]], dtype=np.float32)
    probs = _softmax(logits)
    assert probs.shape == (1, 2)
    assert abs(float(probs.sum()) - 1.0) < 1e-5

    # OnnxReviewEngine missing model file raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        OnnxReviewEngine(tmp_path)


def test_onnx_engine_full_flow(tmp_path):
    import json
    import onnx
    from onnx import helper, TensorProto

    input_ids = helper.make_tensor_value_info('input_ids', TensorProto.INT64, [1, 128])
    attention_mask = helper.make_tensor_value_info('attention_mask', TensorProto.INT64, [1, 128])
    logits = helper.make_tensor_value_info('logits', TensorProto.FLOAT, [1, 2])

    const_node = helper.make_node(
        'Constant',
        inputs=[],
        outputs=['logits'],
        value=helper.make_tensor('const_tensor', TensorProto.FLOAT, [1, 2], [0.2, 0.8])
    )

    graph = helper.make_graph([const_node], 'dummy_graph', [input_ids, attention_mask], [logits])
    model = helper.make_model(
        graph,
        producer_name='ritadrishti_test',
        ir_version=8,
        opset_imports=[helper.make_opsetid("", 17)]
    )

    fp32_path = tmp_path / "model.fp32.onnx"
    onnx.save(model, str(fp32_path))

    tok_data = {
        "version": "1.0",
        "truncation": None,
        "padding": None,
        "normalizer": None,
        "pre_tokenizer": None,
        "post_processor": None,
        "decoder": None,
        "model": {
            "type": "WordPiece",
            "unk_token": "[UNK]",
            "continuing_subword_prefix": "##",
            "max_input_chars_per_word": 100,
            "vocab": {"[PAD]": 0, "[UNK]": 1, "[CLS]": 2, "[SEP]": 3, "[MASK]": 4, "test": 5}
        }
    }
    (tmp_path / "tokenizer.json").write_text(json.dumps(tok_data))

    from backend.app.ml.onnx_engine import OnnxReviewEngine, load_encoder
    enc = load_encoder(tmp_path, max_len=128)
    i_ids, a_mask = enc("Test review text")
    assert i_ids.shape == (1, 128)
    assert a_mask.shape == (1, 128)

    cache = tmp_path / "cache"
    engine = OnnxReviewEngine(tmp_path, mode="cpu", cache_dir=cache)
    score_res = engine.score("Great test review")
    assert "fake_probability" in score_res
    assert "label" in score_res
    assert "accelerator" in score_res
    assert isinstance(engine.info_dict, dict)
    assert score_res["label"] == "likely_fake"

    probs = engine.predict_proba(["Review 1", "Review 2"])
    assert len(probs) == 2

    accelerator = SnapdragonNPUAccelerator(onnx_model_path=str(fp32_path), mode="cpu")
    run_res = accelerator.run_npu_inference(i_ids, a_mask)
    assert run_res["active_provider"] == CPU_EP
    bench_res = accelerator.benchmark_cpu_vs_npu(iterations=2)
    assert bench_res["iterations"] == 2


def test_tokenizer_json_load_encoder(tmp_path):
    import json
    tok_json = tmp_path / "tokenizer.json"
    tok_data = {
        "version": "1.0",
        "truncation": None,
        "padding": None,
        "normalizer": None,
        "pre_tokenizer": None,
        "post_processor": None,
        "decoder": None,
        "model": {
            "type": "WordPiece",
            "unk_token": "[UNK]",
            "continuing_subword_prefix": "##",
            "max_input_chars_per_word": 100,
            "vocab": {"[PAD]": 0, "[UNK]": 1, "[CLS]": 2, "[SEP]": 3, "[MASK]": 4, "test": 5}
        }
    }
    tok_json.write_text(json.dumps(tok_data))
    
    from backend.app.ml.onnx_engine import load_encoder
    enc = load_encoder(tmp_path, max_len=128)
    ids, mask = enc("test")
    assert ids.shape == mask.shape == (1, 128)
    assert ids.dtype == mask.dtype == np.int64
    # "test" is the only ordinary token in this local WordPiece vocabulary.
    assert ids[0, 0] == 5
    assert mask[0, 0] == 1
    assert not ids[0, 1:].any()
    assert not mask[0, 1:].any()
    unknown_ids, _ = enc("unseen")
    assert unknown_ids[0, 0] == 1


def test_accelerator_cache_dir_and_fp16(tmp_path):
    import onnx
    from onnx import helper, TensorProto
    from backend.app.ml.accelerator import create_session

    input_ids = helper.make_tensor_value_info('input_ids', TensorProto.INT64, [1, 128])
    logits = helper.make_tensor_value_info('logits', TensorProto.FLOAT, [1, 2])
    const_node = helper.make_node(
        'Constant',
        inputs=[],
        outputs=['logits'],
        value=helper.make_tensor('const_tensor', TensorProto.FLOAT, [1, 2], [0.1, 0.9])
    )
    graph = helper.make_graph([const_node], 'dummy_graph', [input_ids], [logits])
    model = helper.make_model(
        graph,
        producer_name='test',
        ir_version=8,
        opset_imports=[helper.make_opsetid("", 17)]
    )
    model_path = tmp_path / "model.onnx"
    onnx.save(model, str(model_path))

    sess, info = create_session(model_path, mode="cpu", cache_dir=tmp_path / "c", fp16=False)
    assert info.requested == "cpu"
    assert sess is not None


def test_snapdragon_accelerator_invalid_file(tmp_path):
    non_existent = tmp_path / "non_existent.onnx"
    acc = SnapdragonNPUAccelerator(onnx_model_path=str(non_existent), mode="cpu")
    assert acc.session is None
    with pytest.raises(RuntimeError):
        acc.run_npu_inference(None)


def test_extra_agent_and_ml_coverage():
    from backend.app.ml.sentiment_engine import SentimentEngine
    se = SentimentEngine()
    res = se.analyze_sentiment("This is a fantastic product!")
    assert "label" in res


@pytest.mark.asyncio
async def test_healthz_and_readyz_npu_probes(client, monkeypatch):
    from backend.app.config import settings

    monkeypatch.setattr(settings, "ENABLE_NPU", True)
    monkeypatch.setenv("ACCELERATOR", "cpu")
    expected = {
        "enabled": True,
        "qnn_available": qnn_available(),
        "requested_mode": "cpu",
    }
    health = await client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["npu"] == expected

    ready = await client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["database"] == "connected"
    assert ready.json()["npu"] == expected


@pytest.mark.asyncio
async def test_readyz_database_failure(client, db_session, monkeypatch):
    async def fail_query(*args, **kwargs):
        raise RuntimeError("internal connection details")

    monkeypatch.setattr(db_session, "execute", fail_query)
    response = await client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert "internal connection details" not in response.text


def test_accelerator_corrupt_file_fallback(tmp_path):
    from backend.app.ml.accelerator import create_session
    corrupt_file = tmp_path / "corrupt.onnx"
    corrupt_file.write_bytes(b"not an onnx file")
    
    with pytest.raises(Exception):
        create_session(corrupt_file, mode="npu")


def test_validate_production_secrets_pass():
    from backend.app.config import validate_production_secrets
    validate_production_secrets()


def test_accelerator_qnn_backend_helper():
    from backend.app.ml.accelerator import _qnn_backend
    backend_lib = _qnn_backend()
    assert "QnnHtp" in backend_lib


@pytest.mark.parametrize("cached", [False, True])
def test_auto_recovers_from_qnn_startup_failure(tmp_path, monkeypatch, cached):
    """Simulate a driver error, then load the original model on a real CPU session."""
    from pathlib import Path
    from backend.app.ml import accelerator

    model = Path("backend/app/ml/artifacts/onnx/model.fp32.onnx")
    cache = tmp_path / "contexts"
    context = cache / "model.fp32_ctx.onnx"
    if cached:
        cache.mkdir()
        context.write_bytes(b"stale context")

    cpu_session = accelerator.ort.InferenceSession
    attempts = []

    def open_session(path, sess_options, providers):
        attempts.append(Path(path))
        if providers == [CPU_EP]:
            return cpu_session(path, sess_options=sess_options, providers=providers)
        provider, options = providers[0]
        assert provider == accelerator.QNN_EP
        assert options["enable_htp_fp16_precision"] == "0"
        if not cached:
            assert sess_options.get_session_config_entry("ep.context_enable") == "1"
            assert sess_options.get_session_config_entry("ep.context_file_path") == str(context)
        raise RuntimeError("QNN driver unavailable")

    monkeypatch.setattr(accelerator, "qnn_available", lambda: True)
    monkeypatch.setattr(accelerator.ort, "InferenceSession", open_session)
    session, info = accelerator.create_session(model, mode="auto", cache_dir=cache, fp16=False)
    assert attempts == [context if cached else model, model]
    assert session.get_providers() == [CPU_EP]
    assert info.active_providers == (CPU_EP,)
    assert info.npu_active is False
    assert "QNN driver unavailable" in info.note

    # A caller requiring the NPU must see the driver error without a CPU retry.
    attempts.clear()
    with pytest.raises(RuntimeError, match="QNN driver unavailable"):
        accelerator.create_session(model, mode="npu", cache_dir=cache, fp16=False)
    assert attempts == [context if cached else model]


def test_unreadable_tokenizer_fails_before_inference(tmp_path, monkeypatch):
    import sys
    from backend.app.ml.onnx_engine import load_encoder

    # The optional transformers fallback is absent in a minimal deployment.
    monkeypatch.setitem(sys.modules, "transformers", None)
    (tmp_path / "tokenizer.json").write_text("invalid JSON")
    with pytest.raises(FileNotFoundError, match="Tokenizer definition"):
        load_encoder(tmp_path)
