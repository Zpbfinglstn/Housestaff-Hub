"""The AI providers the chief can choose from: addresses, and how to set each up.

Addresses, sign-in and free plans were taken from each provider's own
documentation on 2026-12-31 (``docs`` below). ``free`` is only filled in where
that documentation says so. Nothing here is sent anywhere; services/ai_client.py
does the talking.
"""

from dataclasses import asdict, dataclass

OPENAI_STYLE = "openai"  # POST /chat/completions, GET /models
ANTHROPIC_STYLE = "anthropic"  # POST /messages, GET /models

# The address is the one thing people get wrong with a server of their own.
_ADDRESS_STEP = (
    "Below, enter the network address of the computer that runs it, for example {example}. "
    "Do not use “localhost”, even if it is the same computer: Housestaff Hub runs in its own "
    "container, where “localhost” means the container. On that computer, “ipconfig” (Windows), "
    "“ip addr” (Linux) or the network settings (Mac) show its address."
)
_FIREWALL_STEP = "If that computer has a firewall, allow port {port} from the Housestaff Hub server only."


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    summary: str
    base_url: str  # for an own server: only an example of what to type
    steps: tuple[str, ...]
    docs: str
    style: str = OPENAI_STYLE
    own_address: bool = False  # the chief types the address
    needs_key: bool = True
    local: bool = False
    free: str = ""
    default_model: str = ""
    key_url: str = ""
    # What the provider calls the limit on the length of an answer.
    length_field: str = "max_tokens"
    takes_temperature: bool = True


def _own_server(example: str, *before: str) -> tuple[str, ...]:
    port = example.rsplit(":", 1)[1].split("/")[0]
    return (*before, _FIREWALL_STEP.format(port=port), _ADDRESS_STEP.format(example=example),
            "Press “Load models”, choose one, then “Save and turn on”.")


_OLLAMA = "http://192.168.1.50:11434/v1"
_LM_STUDIO = "http://192.168.1.50:1234/v1"
_LLAMA_CPP = "http://192.168.1.50:9931/v1"

_ALL = (
    Provider(
        id="openrouter",
        label="OpenRouter",
        summary="One account for many models, some of them free. The easiest way to start.",
        base_url="https://openrouter.ai/api/v1",
        free="Free models: 20 requests a minute and 50 a day, without paying anything.",
        default_model="openrouter/free",
        key_url="https://openrouter.ai/keys",
        docs="https://openrouter.ai/docs/quickstart",
        steps=(
            "Open openrouter.ai and create an account. No payment is needed for the free models.",
            "Go to openrouter.ai/keys, create a key and copy it. It starts with “sk-or-”.",
            "Paste it below under “API key”.",
            "Leave the model on “openrouter/free”. It picks one of the free models for each request.",
            "Press “Save and turn on”.",
            "Good to know: some free models may learn from what they are sent. You can forbid that "
            "at openrouter.ai/settings/privacy; fewer free models are available then.",
        ),
    ),
    Provider(
        id="gemini",
        label="Google Gemini",
        summary="Google's models. Has a free plan.",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        free="Free plan for some models. On it, Google uses what you send to improve its products.",
        key_url="https://aistudio.google.com/apikey",
        docs="https://ai.google.dev/gemini-api/docs/openai",
        steps=(
            "Open aistudio.google.com/apikey and sign in with a Google account.",
            "Press “Create API key” and copy the key.",
            "Paste it below. A new key can take a minute before it works.",
            "Press “Load models” and choose one. Not every model is part of the free plan.",
            "Press “Save and turn on”.",
        ),
    ),
    Provider(
        id="groq",
        label="Groq",
        summary="Very fast answers from open models. Has a free plan.",
        base_url="https://api.groq.com/openai/v1",
        free="Free plan with low limits. A long article may be too much for it.",
        key_url="https://console.groq.com/keys",
        docs="https://console.groq.com/docs/openai",
        steps=(
            "Open console.groq.com and create an account.",
            "Go to console.groq.com/keys, create a key and copy it.",
            "Paste it below, press “Load models” and choose one.",
            "Press “Save and turn on”.",
        ),
    ),
    Provider(
        id="openai",
        label="OpenAI",
        summary="The company behind ChatGPT. Paid by use.",
        base_url="https://api.openai.com/v1",
        key_url="https://platform.openai.com/settings/organization/api-keys",
        docs="https://developers.openai.com/api/reference/overview",
        length_field="max_completion_tokens",
        steps=(
            "Open platform.openai.com, create an account and add a payment method.",
            "Under Settings, “API keys”, create a key and copy it.",
            "Paste it below, press “Load models” and choose one. Small models are cheap and enough.",
            "Press “Save and turn on”.",
        ),
    ),
    Provider(
        id="anthropic",
        label="Anthropic (Claude)",
        summary="The Claude models. Paid by use.",
        base_url="https://api.anthropic.com/v1",
        key_url="https://platform.claude.com/",
        docs="https://platform.claude.com/docs/en/api/overview",
        style=ANTHROPIC_STYLE,
        takes_temperature=False,
        steps=(
            "Open platform.claude.com, create an account and set up billing.",
            "Create a Developer API key for one workspace and copy it.",
            "Paste it below, press “Load models” and choose one.",
            "Press “Save and turn on”.",
        ),
    ),
    Provider(
        id="mistral",
        label="Mistral",
        summary="A European provider. Its free plan does not include use by other programs.",
        base_url="https://api.mistral.ai/v1",
        key_url="https://console.mistral.ai/api-keys",
        docs="https://docs.mistral.ai/api",
        steps=(
            "Open console.mistral.ai, create an account and choose a plan with API use, or prepay.",
            "Under “API Keys”, create a key and copy it. It is shown only once.",
            "Paste it below, press “Load models” and choose one.",
            "Press “Save and turn on”.",
        ),
    ),
    Provider(
        id="ollama",
        label="Ollama",
        summary="Runs models on a computer of yours. No key needed.",
        base_url=_OLLAMA,
        docs="https://docs.ollama.com/faq",
        own_address=True,
        needs_key=False,
        local=True,
        steps=_own_server(
            _OLLAMA,
            "Install Ollama from ollama.com on a computer that is always on, and download a model "
            "in it.",
            "Ollama only answers its own computer at first. Set the environment variable "
            "OLLAMA_HOST to 0.0.0.0:11434 and restart Ollama. Linux: “systemctl edit "
            "ollama.service”, add the lines “[Service]” and "
            "“Environment=\"OLLAMA_HOST=0.0.0.0:11434\"”, then “systemctl daemon-reload” and "
            "“systemctl restart ollama”. Mac: “launchctl setenv OLLAMA_HOST \"0.0.0.0:11434\"”. "
            "Windows: “Edit environment variables for your account”.",
            "For whole articles also set OLLAMA_CONTEXT_LENGTH, for example to 16384. Ollama reads "
            "only 4096 tokens (a few pages) unless told otherwise.",
        ),
    ),
    Provider(
        id="lmstudio",
        label="LM Studio",
        summary="Runs models on a computer of yours, with a normal app window. No key needed.",
        base_url=_LM_STUDIO,
        docs="https://lmstudio.ai/docs/developer/core/server/serve-on-network",
        own_address=True,
        needs_key=False,
        local=True,
        steps=_own_server(
            _LM_STUDIO,
            "Install LM Studio from lmstudio.ai on a computer that is always on, and download a "
            "model in it.",
            "In the Developer tab switch on “Start server”, and in the server settings switch on "
            "“Serve on Local Network”.",
            "If you turned on authentication in LM Studio, enter its key below; otherwise leave the "
            "key empty.",
        ),
    ),
    Provider(
        id="llamacpp",
        label="llama.cpp or vLLM",
        summary="For people who already run one of these servers.",
        base_url=_LLAMA_CPP,
        docs="https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md",
        own_address=True,
        needs_key=False,
        local=True,
        steps=_own_server(
            _LLAMA_CPP,
            "llama.cpp: start “llama-server” with “--host 0.0.0.0”. Its port is 9931 (8080 in "
            "older versions) unless you set “--port”.",
            "vLLM: “vllm serve MODEL” listens on port 8000.",
            "If you started it with “--api-key”, enter that key below.",
        ),
    ),
    Provider(
        id="custom",
        label="Other (OpenAI-compatible)",
        summary="Any other service or gateway that offers the “chat completions” interface.",
        base_url="https://ai.example.org/v1",
        docs="https://developers.openai.com/api/reference/overview",
        own_address=True,
        needs_key=False,
        steps=(
            "Look up the “base URL” in the provider's documentation. It usually ends in /v1.",
            "Enter it below, with the API key if the provider gave you one.",
            "Press “Load models” and choose one, or type its name.",
            "Press “Save and turn on”.",
        ),
    ),
)

PROVIDERS = {provider.id: provider for provider in _ALL}
DEFAULT = "openrouter"


def catalogue() -> list[dict]:
    """What the settings page needs to know, in the order to show it."""
    return [asdict(provider) for provider in _ALL]
