"""Web/PWA direct chat adapter and independent queue worker."""

import direct_chat_handler
from . import delivery as qq_delivery
from . import generation as qq_generation
from . import history as qq_history
from . import private_ingress as qq_private_ingress
from . import settings as qq_settings
from . import vision as qq_vision


# ===== 独立专属直连通道（Web/PWA，不依赖 QQ/OneBot） =====
async def _transcribe_direct_audio(path, *, session="", visibility="private"):
    import asr
    return await asr.transcribe_async(path, session=session, visibility=visibility)


async def process_direct_chat_requests():
    """处理专属 Web/PWA 直连通道发来的消息（共用主人完整大脑、记忆与视觉模型）。"""
    return await direct_chat_handler.process_requests({
        "master_qq_ids": qq_settings.MASTER_QQ_IDS,
        "admin_qq_ids": qq_settings.ADMIN_QQ_IDS,
        "master_display_name": qq_settings.MASTER_DISPLAY_NAME,
        "image_url_to_openai_ref": qq_vision.image_url_to_openai_ref,
        "transcribe_audio": _transcribe_direct_audio,
        "remember_private_images": qq_vision.remember_private_images,
        "record_private_observation": qq_private_ingress._record_private_observation,
        "affection_turn": qq_delivery._affection_turn,
        "turn_versions": qq_delivery._TURN_VERSIONS,
        "turn_context": qq_delivery._TURN_CONTEXT,
        "ask_openclaw": qq_generation.ask_openclaw,
        "sticker_wish": qq_delivery.STICKER_WISH,
        "flirt_burst": qq_delivery.FLIRT_BURST,
        "pending_deliveries": qq_delivery._PENDING_DELIVERIES,
        "record_delivered": qq_delivery._record_delivered,
        "save_histories": qq_history.save_histories,
    })


async def direct_chat_worker():
    """Run the direct-chat queue independently of the QQ connection."""
    import direct_chat
    await direct_chat.run_worker(process_direct_chat_requests)
