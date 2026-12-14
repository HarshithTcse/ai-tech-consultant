"""Stage 5 screenshot downloading, Claude Vision analysis, and checkpointed storage."""

from knowledge_brain.images.downloader import (
    DEFAULT_ALLOWED_IMAGE_MEDIA_TYPES,
    DEFAULT_MAX_IMAGE_BYTES,
    DownloadedImage,
    ImageDownloader,
    ImageDownloadError,
    UnsupportedImageError,
    detect_image_media_type,
)
from knowledge_brain.images.pipeline import (
    ConcurrentImageProcessingError,
    ImageProcessingSummary,
    run_image_processing_pipeline,
)
from knowledge_brain.images.repository import (
    find_cached_analysis,
    recover_interrupted_image_records,
    recover_stale_image_jobs,
)
from knowledge_brain.images.vision import (
    DEFAULT_CLAUDE_VISION_MODEL,
    DEFAULT_PROMPT_VERSION,
    ClaudeVisionAnalyzer,
    ImageContext,
    ModelImageLimits,
    VisionAnalysisError,
    VisionAnalysisResult,
    VisionAnalyzer,
    VisionConfigurationError,
    build_untrusted_reference_prompt,
    get_model_image_limits,
    parse_vision_response_text,
)

__all__ = [
    "ClaudeVisionAnalyzer",
    "ConcurrentImageProcessingError",
    "DEFAULT_ALLOWED_IMAGE_MEDIA_TYPES",
    "DEFAULT_CLAUDE_VISION_MODEL",
    "DEFAULT_MAX_IMAGE_BYTES",
    "DEFAULT_PROMPT_VERSION",
    "DownloadedImage",
    "ImageContext",
    "ImageDownloadError",
    "ImageDownloader",
    "ImageProcessingSummary",
    "ModelImageLimits",
    "UnsupportedImageError",
    "VisionAnalysisError",
    "VisionAnalysisResult",
    "VisionAnalyzer",
    "VisionConfigurationError",
    "build_untrusted_reference_prompt",
    "detect_image_media_type",
    "find_cached_analysis",
    "get_model_image_limits",
    "parse_vision_response_text",
    "recover_interrupted_image_records",
    "recover_stale_image_jobs",
    "run_image_processing_pipeline",
]
