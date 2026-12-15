from google import genai
from google.genai import types

# Newer google-genai releases default to the stable v1 endpoint, which answers 400 "Developer instruction is
# not enabled for api version v1" to any request with a system instruction. Pin v1beta so the SDK version
# the image happens to install does not change what works.
_API_VERSION = "v1beta"


def new_genai_client(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version=_API_VERSION))
