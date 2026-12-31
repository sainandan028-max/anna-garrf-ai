"""Multimodal text and image inference execution for GARRF-Anna 9B."""

import base64
import io
import threading
from typing import Any

from ..schemas.ai import ChatMessage
from .model_manager import model_manager


def _decode_base64_image(b64_data: str) -> Any:
    from PIL import Image

    raw = base64.b64decode(b64_data)
    return Image.open(io.BytesIO(raw)).convert("RGB")


def generate_local_response(
    messages: list[ChatMessage],
    max_tokens: int = 1024,
    temperature: float = 0.3,
    weights_path: str = "",
    cancel_event: threading.Event | None = None,
) -> tuple[str, dict[str, Any]]:
    """Run serialized local inference on the loaded Qwen3.5 multimodal processor & model."""
    model, processor, device = model_manager.load_model(weights_path=weights_path)

    hf_messages: list[dict[str, Any]] = []
    pil_images: list[Any] = []
    for m in messages:
        if m.image_base64:
            img = _decode_base64_image(m.image_base64)
            pil_images.append(img)
            hf_messages.append(
                {
                    "role": m.role,
                    "content": [
                        {"type": "image", "image": img},
                        {"type": "text", "text": m.content},
                    ],
                }
            )
        else:
            hf_messages.append({"role": m.role, "content": [{"type": "text", "text": m.content}]})

    with model_manager.inference_lock:
        import torch
        from transformers import StoppingCriteria, StoppingCriteriaList

        prompt_text = processor.apply_chat_template(
            hf_messages, tokenize=False, add_generation_prompt=True
        )
        proc_kwargs: dict[str, Any] = {"text": [prompt_text], "padding": True, "return_tensors": "pt"}
        if pil_images:
            proc_kwargs["images"] = pil_images
        inputs = processor(**proc_kwargs)
        if device == "cuda":
            inputs = {k: v.to("cuda") if hasattr(v, "to") else v for k, v in inputs.items()}

        stopping = None
        if cancel_event is not None:
            class _CancelCriteria(StoppingCriteria):
                def __call__(self, input_ids, scores, **kwargs) -> bool:
                    return cancel_event.is_set()

            stopping = StoppingCriteriaList([_CancelCriteria()])

        gen_kwargs: dict[str, Any] = {
            **inputs,
            "max_new_tokens": max_tokens,
            "do_sample": temperature > 0.0,
        }
        if temperature > 0.0:
            gen_kwargs["temperature"] = temperature
        if stopping is not None:
            gen_kwargs["stopping_criteria"] = stopping

        with torch.no_grad():
            output_ids = model.generate(**gen_kwargs)

        prompt_len = inputs["input_ids"].shape[1]
        generated_ids = output_ids[:, prompt_len:]
        decoded = processor.batch_decode(generated_ids, skip_special_tokens=True)[0].strip()
        usage = {
            "prompt_tokens": int(prompt_len),
            "completion_tokens": int(generated_ids.shape[1]),
        }
        return decoded, usage
