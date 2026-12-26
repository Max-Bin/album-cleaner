"""Minimal client for any OpenAI-compatible chat completions endpoint with image input."""
import base64
import json
import os
import time
import urllib.error
import urllib.request


class AIError(RuntimeError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward the API key or images to a host the user did not configure."""

    def redirect_request(self, *args):
        return None


class Client:
    def __init__(self, settings, retries=4, backoff=2):
        if not settings["base_url"] or not settings["model"]:
            raise SystemExit("Set ai.base_url and ai.model in config.json, or ALBUM_CLEANER_BASE_URL and "
                             "ALBUM_CLEANER_MODEL. Without them, skip this step: the plan then uses "
                             "on-device labels only.")
        self.url = settings["base_url"].rstrip("/") + "/chat/completions"
        self.model = settings["model"]
        self.key = os.environ.get(settings["api_key_env"], "")
        self.extra = settings["extra_body"]
        self.timeout = settings["timeout"]
        self.retries, self.backoff = retries, backoff
        self.opener = urllib.request.build_opener(NoRedirect)

    def ask(self, prompt, jpeg):
        image = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        body = {"model": self.model, "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image}}]}], **self.extra}
        headers = {"Content-Type": "application/json", "User-Agent": "album-cleaner"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        request = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        for attempt in range(self.retries):
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    content = json.load(response)["choices"][0]["message"]["content"]
                if not isinstance(content, str):
                    raise AIError("The AI endpoint returned no text.")
                return content
            except urllib.error.HTTPError as e:
                error = f"HTTP {e.code}: {e.read(300).decode(errors='replace')}"
                if e.code != 429 and e.code < 500:
                    raise AIError(error)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                error = str(e)
            except (KeyError, IndexError, TypeError, ValueError):
                raise AIError("The AI endpoint did not return a chat completion.")
            if attempt < self.retries - 1:
                time.sleep(self.backoff * 2 ** attempt)
        raise AIError(f"Gave up after {self.retries} tries. {error}")


def parse_json(text):
    """The first JSON object in a reply, even inside a code fence or after some prose."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start >= 0:
        try:
            return decoder.raw_decode(text, start)[0]
        except ValueError:
            start = text.find("{", start + 1)
    raise AIError("No JSON in the reply: " + text[:200])
