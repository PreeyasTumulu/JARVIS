"""Configuration: committed defaults, local overrides, and secrets from .env.

Load order (later wins): config/jarvis.toml, config/machine.toml (what the first start picked for
this PC), config/local.toml, explicit overrides.
Tables merge key by key, lists replace. Unknown keys are rejected so typos fail loudly.
"""

from __future__ import annotations

import codecs
import json
import logging
import os
import tomllib
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from jarvis.tools.base import Risk, Sensitivity

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGES = REPO_ROOT / "packages.cmd"  # only an installed Jarvis has it (ADR-181)
MACHINE = "machine.toml"
log = logging.getLogger(__name__)


class ConfigError(Exception):
    """The configuration is missing or invalid. `file` is the one to put right, if it is yours."""

    def __init__(self, message: str, file: Path | None = None) -> None:
        super().__init__(message)
        self.file = file


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentSettings(_Section):
    max_iterations: int = Field(default=6, ge=1, le=20)
    turn_timeout_s: float = Field(default=180, gt=0)
    tool_timeout_s: float = Field(default=20, gt=0)
    max_tool_calls_per_step: int = Field(default=4, ge=1)
    max_tool_calls_per_turn: int = Field(default=8, ge=1, le=40)  # the guard's step cap
    history_turns: int = Field(default=8, ge=0)
    history_chars: int = Field(default=10_000, ge=1000)  # and at most this much of them
    max_tool_result_chars: int = Field(default=4000, ge=200)
    tool_routing: Literal["keywords", "all"] = "keywords"
    # When no keyword matches, pick tool groups by meaning with an embedding model (ADR-063).
    semantic_routing: bool = True
    semantic_model: str = "nomic-embed-text"
    semantic_threshold: float = Field(default=0.62, gt=0, lt=1)
    semantic_timeout_s: float = Field(default=2.0, gt=0)


class ProviderSettings(_Section):
    base_url: str
    model: str
    api_key_env: str = ""
    temperature: float = Field(default=0.2, ge=0, le=2)
    timeout_s: float = Field(default=120, gt=0)
    max_tokens: int | None = Field(default=300, ge=16)  # caps rambling replies (and their wait)
    # Ollama only: how long the model stays loaded after a request. "-1" keeps it loaded while
    # Jarvis runs (released when Jarvis stops), "30m" for 30 minutes. Empty: the server's default.
    keep_alive: str = ""
    # For a model that thinks before it answers: "none" switches that off where the server can do
    # it (Ollama can), the others say how much. Empty: the server's default.
    reasoning: Literal["", "none", "low", "medium", "high"] = ""

    def api_key(self) -> str:
        """Return the API key from the environment, or a placeholder for keyless servers."""
        if not self.api_key_env:
            return "not-needed"  # Ollama ignores the key, but the client requires one
        key = os.environ.get(self.api_key_env, "")
        if not key:
            raise ConfigError(
                f"Environment variable {self.api_key_env} is not set. Add it to .env "
                "(see .env.example)."
            )
        return key


class LLMSettings(_Section):
    default: str = "local"
    providers: dict[str, ProviderSettings]

    def active(self) -> ProviderSettings:
        try:
            return self.providers[self.default]
        except KeyError:
            raise ConfigError(
                f"llm.default is '{self.default}' but no [llm.providers.{self.default}] exists."
            ) from None


class RouterSettings(_Section):
    # Cloud providers from [llm.providers], tried in order for heavy questions that touch only
    # public data. A provider without its API key in .env is skipped; empty means local only.
    cloud: list[str] = []
    escalate: Literal["auto", "explicit", "never"] = "auto"
    daily_requests: dict[str, int] = {}  # per provider, to stay inside a free tier's daily limit
    cooldown_s: float = Field(default=300, gt=0)  # a provider that failed is skipped this long
    # The stages a request passes through, in order, until one handles it (ADR-083). Every
    # stage but "agent" answers without a model; "agent" must come last.
    pipeline: list[
        Literal["in_app", "exact_phrase", "arithmetic", "follow_up", "template", "agent"]
    ] = [
        "in_app",
        "exact_phrase",
        "arithmetic",
        "follow_up",
        "template",
        "agent",
    ]
    # A slower stage counts as no match. A busy PC can hold up a rule for a moment, and the model it
    # would go to instead takes seconds.
    stage_timeout_ms: int = Field(default=500, ge=10, le=5000)

    @model_validator(mode="after")
    def _agent_last(self) -> RouterSettings:
        if not self.pipeline or self.pipeline[-1] != "agent" or self.pipeline.count("agent") != 1:
            raise ValueError('router.pipeline must end with "agent", and name it once')
        if len(set(self.pipeline)) != len(self.pipeline):
            raise ValueError("router.pipeline names a stage twice")
        return self


class MemorySettings(_Section):
    """What the local model is shown of your memories each turn (ADR-084)."""

    # Facts about you ("my manager is Ravi") and about what you are working on ("the report
    # is due Friday"), each within its own character budget sized for an 8B model's context.
    user_chars: int = Field(default=1200, ge=0, le=8000)
    context_chars: int = Field(default=600, ge=0, le=8000)


class SafetySettings(_Section):
    app_allowlist: list[str] = []
    unlisted_apps: Literal["confirm", "block"] = "confirm"
    confirm_timeout_s: float = Field(default=30, gt=0)
    tool_risk_overrides: dict[str, Risk] = {}
    safe_to_close: list[str] = []
    # Apps where click, type_text, and press_keys run without asking (destructive targets still
    # ask). Messaging apps and terminals always ask, whatever this says (tools/ui/guard.py).
    trusted_ui_apps: list[str] = []
    # Tools whose yes has to be held on a button, on top of those that delete or pay for good
    # (ADR-164): ["send_email", "send_whatsapp"]. They must be tools that ask.
    hold_to_confirm: list[str] = []


class AppsSettings(_Section):
    match_threshold: float = Field(default=75, ge=0, le=100)
    aliases: dict[str, str] = {}
    # What speech recognition writes for an app's name: "cloud" is how it hears Claude.
    sounds_like: dict[str, str] = {}
    process_names: dict[str, str] = {}  # app name to executable, for matching open windows
    open_wait_s: float = Field(default=10, ge=0, le=60)  # how long "open" waits for a window


class FilesSettings(_Section):
    allowed_folders: list[str] = ["{documents}", "{desktop}", "{downloads}"]
    blocked_patterns: list[str] = []
    blocked_extensions: list[str] = []
    confirm_extensions: list[str] = []
    skip_dirs: list[str] = []
    index_max_age_hours: float = Field(default=12, gt=0)
    max_indexed_files: int = Field(default=300_000, ge=1000)
    read_max_chars: int = Field(default=6000, ge=500)
    read_max_mb: float = Field(default=25, gt=0)
    everything: Literal["auto", "never"] = "auto"


class SearchSettings(_Section):
    # Asked in this order until one has results (tools/web/search.py says what each one is)
    engines: list[Literal["keenable", "ddgs", "wikipedia"]] = ["keenable", "ddgs", "wikipedia"]
    max_results: int = Field(default=5, ge=1, le=10)
    region: str = "us-en"  # for ddgs
    # Extra or changed sites for search_site: name to a search address with {q} (the query,
    # form encoded) or {p} (path encoded), e.g. {"amazon" = "https://www.amazon.com/s?k={q}"}.
    sites: dict[str, str] = {}


class WebSettings(_Section):
    fetch_max_chars: int = Field(default=6000, ge=500)  # page text the model gets to see
    fetch_max_mb: float = Field(default=3, gt=0)  # larger downloads are cut off


class MarketSettings(_Section):
    # Tried in order. Providers without an API key in .env are skipped; yfinance needs none.
    providers: list[Literal["finnhub", "twelvedata", "alphavantage", "yfinance"]] = [
        "finnhub",
        "twelvedata",
        "alphavantage",
        "yfinance",
    ]
    aliases: dict[str, str] = {}  # spoken name to ticker, for example "nifty" = "^NSEI"
    # When search finds the same company on one of these exchanges, use that listing
    # (Infosys on NSE, INFY.NS, rather than its US share, INFY).
    prefer_listings: list[str] = []
    crypto_currency: str = "USD"  # used when a crypto question names no currency


class WeatherSettings(_Section):
    home: str = ""  # your city, used when a question names no place
    units: Literal["celsius", "fahrenheit"] = "celsius"


class SystemSettings(_Section):
    screenshot_folder: str = "{pictures}/Screenshots"


class UISettings(_Section):
    read_max_chars: int = Field(default=6000, ge=500)  # window text the model gets to see
    window_wait_s: float = Field(default=10, gt=0)  # for an app that type_text had to start
    # Read a window's pixels with Windows OCR when UI Automation finds less text (ADR-067).
    ocr_fallback: bool = True
    ocr_min_chars: int = Field(default=40, ge=0)


class OperateSettings(_Section):
    """Working through a task inside one app, step by step (ADR-111)."""

    enabled: bool = True
    max_steps: int = Field(default=15, ge=1, le=60)
    max_seconds: float = Field(default=150, ge=10, le=600)
    settle_s: float = Field(default=0.5, ge=0, le=5)  # for the app to react before looking


class BrowserSettings(_Section):
    # auto: your Windows default browser when it is Brave, Chrome, or Edge, else Edge (ADR-049).
    # brave, chrome, msedge: that browser. chromium: Playwright's own build, after
    # `uv run playwright install chromium`. executable: a full path, which wins over channel.
    channel: Literal["auto", "brave", "msedge", "chromium", "chrome"] = "auto"
    executable: str = ""
    read_max_chars: int = Field(default=6000, ge=500)  # page text the model gets to see
    max_elements: int = Field(default=60, ge=10, le=300)  # links, buttons, and fields listed
    navigation_timeout_s: float = Field(default=30, gt=0)


class ContactsSettings(_Section):
    # Numbers saved without a country code get this one, for example "91" for India.
    default_country_code: str = Field(default="", pattern=r"^\d{0,3}$")
    match_threshold: float = Field(default=85, ge=0, le=100)
    learn_names: bool = True  # the chat names WhatsApp shows, and names it misheard (ADR-169)


class WhatsAppSettings(_Section):
    # auto: WhatsApp Web in Jarvis's own browser profile, or the desktop app if Web is not
    # linked or will not load. Nothing falls back once Enter may have been pressed.
    method: Literal["auto", "web", "desktop"] = "auto"
    max_chars: int = Field(default=1000, ge=10, le=4000)
    verify_timeout_s: float = Field(default=15, gt=0)  # wait for the sent and delivered ticks


class NotificationsSettings(_Section):
    enabled: bool = True
    # Apps whose notifications Jarvis may read, by display name or app id. Everything else is
    # never read past its app name, and never stored.
    apps: list[str] = ["WhatsApp"]
    poll_s: float = Field(default=2, ge=0.5)  # how often the notification center is checked
    keep_days: float = Field(default=7, gt=0)  # older notification text is deleted
    max_read: int = Field(default=5, ge=1, le=20)  # notifications read out at once


class HistorySettings(_Section):
    """How long past commands and the audit log are kept; 0 keeps them forever (ADR-075)."""

    keep_days: float = Field(default=90, ge=0)  # commands, answers, their vectors, done reminders
    audit_keep_days: float = Field(default=365, ge=0)


class ServerSettings(_Section):
    port: int = Field(default=8765, ge=1024, le=65535)  # always on 127.0.0.1, never the network
    speak_replies: bool = False  # also say the answers to commands sent through the local API


class LinkSettings(_Section):
    """Your phone, linked to this PC (ADR-184). Nothing listens until you show the QR code, or a
    phone is linked."""

    enabled: bool = True
    port: int = Field(default=8766, ge=1024, le=65535)  # a second one, encrypted, for your phones


class ModeSettings(_Section):
    """Several things set at once by one phrase, such as "start study mode" (ADR-112)."""

    names: list[str] = []  # other names for it, for example "valo" for "valorant"
    open: list[str] = []  # apps
    close: list[str] = []  # apps; ones not in safety.safe_to_close still ask
    urls: list[str] = []
    volume: int | None = Field(default=None, ge=0, le=100)
    brightness: int | None = Field(default=None, ge=0, le=100)
    theme: Literal["dark", "light", ""] = ""
    focus_minutes: float | None = Field(default=None, gt=0, le=480)
    keep_awake: bool = False


class NotchSettings(_Section):
    """The panel at the top of the screen that shows what Jarvis is doing (ADR-110)."""

    enabled: bool = True
    timers: bool = True  # a running timer counts down in a bubble beside it
    hide_from_capture: bool = True  # not in screenshots, recordings, or screen sharing
    hide_in_fullscreen: bool = True  # over a game or a presentation, only questions appear
    lip: bool = True  # a small lip stays at the edge of the screen while Jarvis waits
    motion: Literal["windows", "full", "calm"] = "windows"  # follows Windows' animation switch
    graphics: bool = True  # draw on the graphics chip; off is plainer and needs no driver
    edge_light: bool = True  # light around the screen while Jarvis listens; needs `graphics`
    music: bool = True  # what is playing, in a bubble; a click pauses it
    progress: bool = True  # downloads, and copies and installers that show a percentage
    calendar: bool = True  # an appointment that begins within ten minutes
    drop_files: bool = True  # files dropped on the notch can be summed up or sent to the phone
    fps: int = Field(default=0, ge=0, le=240)  # 0 follows the screen
    scale: float = Field(default=0, ge=0, le=4)  # 0 follows Windows' display scaling


class BridgeSettings(_Section):
    """Claude Code asks you through Jarvis: questions, permissions, notices (ADR-051)."""

    enabled: bool = True
    answer_timeout_s: float = Field(default=120, gt=0)  # then Claude Code asks as usual
    questions: bool = True  # answer AskUserQuestion by voice or the page
    permissions: bool = True  # allow or deny tool permissions by a clear spoken yes or no
    announce: bool = True  # say "Claude is waiting for you" and "Claude finished"
    # Reach your phone when nobody answers at the PC (ADR-052, ADR-098): "" (off), "ntfy",
    # "twilio", or "kdeconnect" (a notification over your Wi-Fi, then ntfy buttons if set up).
    phone: Literal["", "ntfy", "twilio", "kdeconnect"] = "kdeconnect"
    escalate_after_s: float = Field(default=45, gt=0)


class PhoneSettings(_Section):
    """Your phone: alerts and files through KDE Connect, ntfy pushes, calls (ADR-098)."""

    number: str = ""  # your own number, e.g. "+919876543210" (local.toml only)
    kdeconnect: bool = True  # ring, notify, and send files over your own Wi-Fi
    kdeconnect_cli: str = "kdeconnect-cli"  # installed with the KDE Connect app
    device: str = ""  # the KDE Connect device name or id; "" uses the one paired phone
    ntfy_alerts: bool = True  # alerts go by ntfy when the phone is not on the Wi-Fi
    ntfy_server: str = "https://ntfy.sh"  # or your own ntfy server
    ntfy_topic: str = ""  # a long random topic name; anyone who knows it can read it
    twilio_from: str = ""  # a Twilio number that may call yours
    twilio_flow_sid: str = ""  # the Studio flow from docs/twilio-ask-flow.json


class CallsSettings(_Section):
    """How "call mom" reaches them (ADR-069)."""

    method: Literal["whatsapp", "phone_link"] = "whatsapp"


class ClipboardSettings(_Section):
    """ "The second last thing I copied" (ADR-077). Off until you turn it on."""

    history: bool = False
    max_items: int = Field(default=20, ge=1, le=200)  # kept in memory only, never on disk
    max_chars: int = Field(default=20000, ge=100)  # anything longer is not kept
    poll_s: float = Field(default=1, ge=0.2)


class TTSSettings(_Section):
    engine: Literal["piper", "sapi"] = "piper"
    piper_voice: str = "en_GB-alan-medium"
    piper_speed: float = Field(default=1.0, gt=0.25, le=3.0)
    rate: int = Field(default=0, ge=-10, le=10)  # SAPI only
    stream: bool = True  # speak the reply sentence by sentence while the model writes it


class VoiceSettings(_Section):
    input_device: str | int | None = None  # None means the Windows default microphone
    # The first time: say hello, show three things to try, offer to learn your voice (ADR-175).
    first_minute: bool = True
    ptt_hotkey: str = "ctrl+alt+j"
    stop_hotkey: str = "ctrl+alt+x"
    stt_model: str = "small.en"
    stt_device: Literal["cpu", "cuda", "auto"] = "auto"  # auto: the GPU with the gpu extra
    stt_compute_type: str = "int8"
    stt_cpu_threads: int = Field(default=8, ge=0)  # 0 lets CTranslate2 decide
    stt_beam_size: int = Field(default=1, ge=1, le=10)
    # Whisper looks at 30 s however short the clip is. Padding to this instead is 4 to 5 times
    # faster; below 8 it starts to repeat itself. 30 is the old, slow way (ADR-115).
    stt_window_s: float = Field(default=10, ge=8, le=30)
    stt_language: str | None = "en"
    stt_hint: str = (
        "Jarvis, open Claude, open Brave, new tab, search, close, Spotify, WhatsApp, VS Code, "
        "Docker, Notepad, Chrome, Calculator."
    )
    wake_word: str = "hey_jarvis"
    wake_word_enabled: bool = False
    wake_threshold: float = Field(default=0.5, gt=0, lt=1)
    # Your trained verifier (jarvis voice --train-wake) decides once the model scores this.
    wake_verifier: bool = True  # use it when it exists
    wake_verifier_floor: float = Field(default=0.1, gt=0, lt=1)
    # Hands-free: act on commands said without a key or "Hey Jarvis" (ADR-127). This is how it
    # starts; "start listening", "stop listening", and the tray switch it while Jarvis runs.
    hands_free: bool = False
    # Hear you while Jarvis speaks, where Windows takes its voice out of the microphone (ADR-177).
    talk_over: bool = True
    # "Open Notepad and write ...": Notepad opens while you are still talking (ADR-179).
    head_start: bool = True
    follow_up_s: float = Field(default=10, ge=0, le=60)  # your next words may go on from the answer
    vad_threshold: float = Field(default=0.5, gt=0, lt=1)
    end_silence_ms: int = Field(default=800, ge=200)
    max_utterance_s: float = Field(default=12, gt=1)
    no_speech_timeout_s: float = Field(default=5, gt=0.5)
    earcons: bool = True
    live_transcript: bool = True  # transcribe while you speak, sent to local API clients


class McpServerSettings(_Section):
    """One MCP server: a command over stdio or a URL over Streamable HTTP (ADR-059).

    Secrets are written as $NAME and come from .env; a server whose secrets are not set is
    skipped. Only the tools listed in `tools` reach the model ("*" means every tool).
    """

    enabled: bool = True
    command: str = ""
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str = ""
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=list)
    trusted: bool = False  # tools the server marks read-only may run without asking
    keywords: list[str] = Field(default_factory=list)  # words that offer this server's tools
    risk: dict[str, Risk] = Field(default_factory=dict)  # per tool; can only raise the risk
    # per tool: the parameters the model sees (required ones always); unlisted tools show all
    params: dict[str, list[str]] = Field(default_factory=dict)
    sensitivity: Sensitivity = Sensitivity.PRIVATE
    label: str = ""  # how Jarvis names the server aloud, e.g. "GitHub"

    @model_validator(mode="after")
    def _one_transport(self) -> McpServerSettings:
        if bool(self.command) == bool(self.url):
            raise ValueError("an MCP server needs exactly one of command or url")
        return self


class McpSettings(_Section):
    enabled: bool = True
    connect_timeout_s: float = Field(default=60, gt=0)  # Docker may need to start the image
    call_timeout_s: float = Field(default=30, gt=0)
    servers: dict[str, McpServerSettings] = Field(default_factory=dict)


class McpServerSideSettings(_Section):
    """Jarvis's own tools for other MCP clients, through `jarvis mcp serve` (ADR-085).

    Only public tools can be offered, whatever this list says: an MCP client such as Claude
    Code sends tool results to a cloud model. A private tool listed here is refused at start.
    """

    enabled: bool = True
    tools: list[str] = Field(
        default_factory=lambda: [
            "weather",
            "calculate",
            "convert_currency",
            "market_data",
            "crypto_price",
            "web_search",
            "ring_phone",
            "notify_phone",
        ]
    )


class SpotifySettings(_Section):
    """Search uses SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET from .env (ADR-091)."""

    market: str = Field(
        default="IN", pattern=r"^[A-Z]{2}$"
    )  # the country whose catalogue to search


class DockerProject(_Section):
    path: str  # the folder with the compose file


class DockerRunner(_Section):
    """A fixed way to run a project's code in a container (ADR-106). Speech picks a runner by
    name; the image and the command come only from here."""

    image: str
    command: list[str] = Field(min_length=1)
    folder: str  # mounted at /work, read-only
    network: bool = False  # no internet unless you turn it on here
    memory: str = Field(default="1g", pattern=r"^\d{1,5}[kmg]$")
    cpus: float = Field(default=2, gt=0, le=64)
    timeout_s: float = Field(default=300, gt=0, le=3600)


class DockerSettings(_Section):
    ready_timeout_s: float = Field(default=120, gt=0, le=1800)
    projects: dict[str, DockerProject] = Field(default_factory=dict)  # "shop" = { path = "..." }
    runners: dict[str, DockerRunner] = Field(default_factory=dict)


class ClaudeProject(_Section):
    folder: str  # where Claude Code works; its sessions are kept per folder
    runner: str = ""  # a [docker.runners] name, for "run it in Docker" after Claude is done


class ClaudeSettings(_Section):
    """Claude Code sessions opened and prompted by voice (ADR-105)."""

    enabled: bool = True
    cli: str = ""  # claude.exe; empty finds it on PATH (never a .cmd or .bat)
    # How Claude asks before a change in background runs. bypassPermissions and auto are not
    # allowed: every edit or command waits for your yes through Jarvis.
    permission_mode: Literal["manual", "plan", "dontAsk", "acceptEdits"] = "manual"
    run_timeout_s: float = Field(default=1800, gt=0, le=7200)
    projects: dict[str, ClaudeProject] = Field(default_factory=dict)
    # Who writes down what you say after "type" while the Claude app is in front (ADR-168).
    # "claude": its own microphone button, which sends your voice to Anthropic. "jarvis": Jarvis,
    # on this PC, as in every other app.
    microphone: Literal["claude", "jarvis"] = "claude"


class SshProfile(_Section):
    host: str
    user: str = ""
    port: int = Field(default=22, ge=1, le=65535)
    key: str = ""  # an identity file, for example "~/.ssh/id_ed25519"


class SshSettings(_Section):
    profiles: dict[str, SshProfile] = Field(default_factory=dict)


class GitSettings(_Section):
    repos: dict[str, str] = Field(default_factory=dict)  # name to folder (ADR-094)
    remote: str = Field(default="origin", pattern=r"^[A-Za-z0-9._-]{1,100}$")


class VisionSettings(_Section):
    """Screen understanding with a local vision model (ADR-080, ADR-096)."""

    enabled: bool = True
    model: str = "gemma3:4b"
    keep_alive_s: float = Field(default=30, ge=0, le=3600)  # then the main model loads again
    max_side: int = Field(default=1600, ge=320, le=4096)  # the screenshot is scaled to this
    timeout_s: float = Field(default=120, gt=0)


class NewsSettings(_Section):
    """The daily AI and tech digest from news feeds (ADR-097)."""

    feeds: list[str] = Field(
        default_factory=lambda: [
            "https://hnrss.org/frontpage?points=150",
            "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
            "https://techcrunch.com/category/artificial-intelligence/feed/",
            "https://news.google.com/rss/search?q=artificial+intelligence+when:1d"
            "&hl=en-IN&gl=IN&ceid=IN:en",
        ]
    )
    max_stories: int = Field(default=8, ge=1, le=30)
    max_age_hours: float = Field(default=36, gt=0)
    cache_minutes: float = Field(default=30, ge=0)
    folder: str = "{documents}/Jarvis News"


class NotesSettings(_Section):
    """Notes by voice (ADR-088) and the notetaker (ADR-118)."""

    folder: str = "{documents}/Jarvis Notes"
    hotkey: str = "ctrl+alt+n"  # starts and stops the notetaker; "" for none
    system_audio: bool = True  # also what the PC plays: the other side of a call
    summary: bool = True  # the local model writes a summary and the action items at the end
    max_hours: float = Field(default=4, gt=0, le=12)  # notes nobody stops end by themselves


class MailSettings(_Section):
    """Your mailbox over IMAP and SMTP with an app password in .env (ADR-057)."""

    address: str = ""  # your email address (local.toml)
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    folder: str = "INBOX"
    max_list: int = Field(default=5, ge=1, le=20)  # emails listed at once
    body_chars: int = Field(default=4000, ge=500)  # of one email's text the model sees
    max_reply_chars: int = Field(default=5000, ge=50)
    signature: str = ""  # added under every reply
    timeout_s: float = Field(default=20, gt=0)


class CalendarSettings(_Section):
    """Your calendar's secret iCal address goes in .env as CALENDAR_ICS_URL (ADR-057)."""

    cache_s: float = Field(default=300, ge=0)  # download the calendar at most this often
    max_events: int = Field(default=10, ge=1)
    timeout_s: float = Field(default=20, gt=0)


class BriefingSettings(_Section):
    """The morning briefing (ADR-066)."""

    parts: list[Literal["weather", "calendar", "reminders", "mail", "messages", "news"]] = [
        "weather",
        "calendar",
        "reminders",
        "mail",
        "messages",
        "news",
    ]
    offer: bool = True  # offer it once a day, the first time you use Jarvis in the morning
    offer_from_hour: int = Field(default=6, ge=0, le=23)
    offer_until_hour: int = Field(default=12, ge=1, le=24)


class UpdateSettings(_Section):
    """An installed Jarvis asks GitHub once a day for the newest version (ADR-183)."""

    check: bool = True


class DictationSettings(_Section):
    """Hold a hotkey, speak, and the text is inserted at the cursor (ADR-054)."""

    enabled: bool = True
    hotkey: str = "ctrl+alt+d"
    paste_over_chars: int = Field(default=24, ge=0)  # longer text is pasted; 0 always pastes
    spoken_commands: bool = True  # "new line", "comma", "full stop", "question mark"
    remove_fillers: bool = True  # "um", "uh"
    # Names and terms you use, spelled your way. Whisper is told to expect them, and what it
    # still splits or misspells is put right (ADR-119). For dictation and the notetaker.
    words: list[str] = Field(default_factory=list)
    snippets: dict[str, str] = Field(default_factory=dict)  # what you say = what is written


def default_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Jarvis"


class Settings(_Section):
    agent: AgentSettings = AgentSettings()
    llm: LLMSettings
    router: RouterSettings = RouterSettings()
    memory: MemorySettings = MemorySettings()
    safety: SafetySettings = SafetySettings()
    apps: AppsSettings = AppsSettings()
    files: FilesSettings = FilesSettings()
    search: SearchSettings = SearchSettings()
    web: WebSettings = WebSettings()
    market: MarketSettings = MarketSettings()
    weather: WeatherSettings = WeatherSettings()
    system: SystemSettings = SystemSettings()
    ui: UISettings = UISettings()
    operate: OperateSettings = OperateSettings()
    browser: BrowserSettings = BrowserSettings()
    contacts: ContactsSettings = ContactsSettings()
    whatsapp: WhatsAppSettings = WhatsAppSettings()
    notifications: NotificationsSettings = NotificationsSettings()
    mail: MailSettings = MailSettings()
    calendar: CalendarSettings = CalendarSettings()
    mcp: McpSettings = McpSettings()
    mcp_server: McpServerSideSettings = McpServerSideSettings()
    notes: NotesSettings = NotesSettings()
    vision: VisionSettings = VisionSettings()
    news: NewsSettings = NewsSettings()
    spotify: SpotifySettings = SpotifySettings()
    docker: DockerSettings = DockerSettings()
    claude: ClaudeSettings = ClaudeSettings()
    ssh: SshSettings = SshSettings()
    git: GitSettings = GitSettings()
    briefing: BriefingSettings = BriefingSettings()
    history: HistorySettings = HistorySettings()
    server: ServerSettings = ServerSettings()
    link: LinkSettings = LinkSettings()
    notch: NotchSettings = NotchSettings()
    modes: dict[str, ModeSettings] = Field(default_factory=dict)
    bridge: BridgeSettings = BridgeSettings()
    phone: PhoneSettings = PhoneSettings()
    calls: CallsSettings = CallsSettings()
    clipboard: ClipboardSettings = ClipboardSettings()
    tts: TTSSettings = TTSSettings()
    voice: VoiceSettings = VoiceSettings()
    dictation: DictationSettings = DictationSettings()
    updates: UpdateSettings = UpdateSettings()
    data_dir: Path = Field(default_factory=default_data_dir)

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def browser_profile_dir(self) -> Path:
        return self.data_dir / "browser-profile"

    @property
    def whatsapp_profile_dir(self) -> Path:
        """WhatsApp Web's login lives apart from the browser the model drives (ADR-039)."""
        return self.data_dir / "whatsapp-profile"


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Merge override into base: nested tables merge, everything else replaces."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path, *, required: bool) -> dict[str, Any]:
    if not path.exists():
        if required:
            raise ConfigError(f"Config file not found: {path}")
        return {}
    raw = path.read_bytes()
    # Notepad can put a mark in front of UTF-8, and PowerShell's ">" writes UTF-16.
    wide = raw[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
    try:
        return tomllib.loads(raw.decode("utf-16" if wide else "utf-8-sig").replace("\r\n", "\n"))
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path} must be saved as UTF-8 text.", path) from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} has a mistake: {exc}", path) from exc


# Settings that no longer exist. An old local.toml that still has them loads, with a note in the
# log, instead of failing validation (every section forbids unknown keys).
RETIRED: dict[str, tuple[str, ...] | None] = {
    "overlay": None,  # the whole section: the wake overlay was removed (ADR-081)
    "server": ("open_browser",),  # the page was removed (ADR-081)
}


def _drop_retired(data: dict[str, Any]) -> None:
    for section, keys in RETIRED.items():
        if section not in data:
            continue
        if keys is None:
            del data[section]
            log.info("Ignoring the retired [%s] section in the config", section)
            continue
        for key in keys:
            if isinstance(data[section], dict) and data[section].pop(key, None) is not None:
                log.info("Ignoring the retired setting %s.%s in the config", section, key)


def config_folder() -> Path:
    return Path(os.environ.get("JARVIS_CONFIG_DIR", REPO_ROOT / "config"))


def save_model(provider: str, model: str) -> None:
    """Keep the language model that the first start picked for this PC."""
    (config_folder() / MACHINE).write_text(
        "# Written by the first start of Jarvis. Your own settings go in local.toml, which wins.\n"
        f"[llm.providers.{provider}]\nmodel = {json.dumps(model)}\n",
        encoding="utf-8",
    )


def load_settings(
    config_dir: Path | None = None,
    *,
    include_local: bool = True,
    env_file: Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> Settings:
    """Load and validate settings. Raises ConfigError with a readable message."""
    config_dir = config_dir or config_folder()
    load_dotenv(env_file or REPO_ROOT / ".env", override=False)

    data = _read_toml(config_dir / "jarvis.toml", required=True)
    if include_local:
        for name in (MACHINE, "local.toml"):
            data = deep_merge(data, _read_toml(config_dir / name, required=False))
    if overrides:
        data = deep_merge(data, overrides)
    _drop_retired(data)

    try:
        return Settings.model_validate(data)
    except ValidationError as exc:
        mine = config_dir / "local.toml"
        raise ConfigError(_in_words(exc), mine if mine.exists() else None) from exc


def _in_words(exc: ValidationError) -> str:
    """One line for each mistake, without pydantic's own vocabulary."""
    lines = []
    for error in exc.errors():
        *section, name = [str(part) for part in error["loc"]] or ["the settings"]
        where = f"[{'.'.join(section)}] {name}" if section else name
        if error["type"] == "extra_forbidden":
            lines.append(f"{where}: there is no such setting.")
        else:
            given = str(error["input"])[:60]
            lines.append(f"{where} = {given}: {error['msg'].removeprefix('Value error, ')}.")
    return "There is a mistake in the settings.\n" + "\n".join(lines)
