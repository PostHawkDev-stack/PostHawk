"""Stand-in for llama-cpp-python's picture reader for models with a projector ("mmproj") file."""
import os


class MTMDChatHandler:
    def __init__(self, clip_model_path, verbose=True, **extra):
        if not os.path.isfile(clip_model_path):
            raise ValueError(f"Failed to load the projector: {clip_model_path}")
        self.clip_model_path = clip_model_path
