"""Gemini lane: YouTube URL in, content understanding out. No local download.

Google's Gemini API accepts a public YouTube URL as a fileData part and
ingests the video on Google's side. That routes around this VPS being
bot-walled by youtube.com: the pipeline server never touches YouTube.

Config (.env next to pipeline.py):
  GEMINI_API_KEY   required for this lane (aistudio.google.com -> API key)
  GEMINI_MODEL     optional, default gemini-2.5-flash

Constraints measured/documented: one YouTube URL per request; video must be
public or unlisted (private fails); age-restricted videos fail.
"""
import json
import os
import urllib.error
import urllib.request

API = "https://generativelanguage.googleapis.com/v1beta/models"


def _key():
    k = os.environ.get("GEMINI_API_KEY")
    if not k:
        raise RuntimeError(
            "No GEMINI_API_KEY. Add it to 02_AUTOMATION/revanew_pipeline/.env "
            "(free key from aistudio.google.com)."
        )
    return k


def _model():
    return os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")


def generate(parts, system="", temperature=0.4, max_output_tokens=8192, timeout=300):
    """One generateContent call. parts = list of {text} / {fileData} parts."""
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        },
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    url = f"{API}/{_model()}:generateContent"
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={
            "content-type": "application/json",
            "x-goog-api-key": _key(),
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    cand = (data.get("candidates") or [{}])[0]
    text = "".join(
        p.get("text", "") for p in cand.get("content", {}).get("parts", []) if "text" in p
    )
    if not text:
        raise RuntimeError(
            "Gemini returned no text (finishReason=%s, blocked=%s)"
            % (cand.get("finishReason"), data.get("promptFeedback", {}).get("blockReason"))
        )
    return text


def video_parts(youtube_url, text=""):
    """Build the parts list for one YouTube URL (+optional instruction text)."""
    parts: list = [{"fileData": {"fileUri": youtube_url, "mimeType": "video/mp4"}}]
    if text:
        parts.append({"text": text})
    return parts


NARRATION_SYSTEM = (
    "You are the RevAnew Engine's video reader. You are given one YouTube video. "
    "Produce a faithful CONTENT BRIEF of what the speaker actually says: the topic, "
    "every framework/step/list they present (with their exact names), key claims and "
    "numbers as stated, notable quotes, the voice/tone, and the intended audience. "
    "Ground everything in the video. Never invent sections the video does not have. "
    "If the video is mostly visual with little speech, describe what is shown."
)

NARRATION_INSTRUCTION = (
    "Read this entire video. Return the CONTENT BRIEF as plain markdown with these "
    "sections: TOPIC, FRAMEWORKS, KEY POINTS, QUOTES, VOICE AND TONE, AUDIENCE. "
    "Be dense and complete: downstream stages turn this brief into an ebook, "
    "worksheets, flashcards, emails and a landing page, and they can only use "
    "what is written here. Target 1500-3000 words."
)


def read_video(youtube_url, instruction=""):
    """YouTube URL -> dense content brief text (the transcript stand-in)."""
    return generate(
        video_parts(youtube_url, instruction or NARRATION_INSTRUCTION),
        system=NARRATION_SYSTEM,
        max_output_tokens=16384,
        timeout=420,
    )
