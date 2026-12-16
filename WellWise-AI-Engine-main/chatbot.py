from flask import Flask, request, jsonify
from flask_cors import CORS
from dotenv import load_dotenv
import os
import json
import google.generativeai as genai

# Load environment variables
load_dotenv()

app = Flask(__name__)
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USER_DATA_FILE = os.path.join(BASE_DIR, "user_data.txt")
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
MAX_HISTORY_TURNS = 10

GEMINI_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError("GOOGLE_API_KEY not found in environment variables")
genai.configure(api_key=GEMINI_API_KEY)


def _load_latest_user_context(file_path=USER_DATA_FILE):
    """Load the most recent valid JSON health profile entry from user_data.txt."""
    if not os.path.exists(file_path):
        return None
    with open(file_path, "r", encoding="utf-8") as f:
        lines = f.readlines()
    for line in reversed(lines):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            entry = json.loads(stripped)
            if isinstance(entry, dict):
                return entry.get("data", {})
        except json.JSONDecodeError:
            continue
    return None


def _format_history(history):
    """Format recent conversation turns safely for prompt context."""
    if not isinstance(history, list):
        return ""
    formatted = []
    for item in history[-MAX_HISTORY_TURNS:]:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        sender = item.get("sender")
        role = "User" if sender == "user" else "AI"
        formatted.append(f"{role}: {text.strip()}")
    return "\n".join(formatted)


def _extract_reply_text(response):
    """Safely extract text from a Gemini response without crashing on blocked/empty parts."""
    try:
        text = getattr(response, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip()
    except ValueError:
        pass

    candidates = getattr(response, "candidates", None) or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        texts = [getattr(p, "text", "") for p in parts if isinstance(getattr(p, "text", None), str)]
        joined = "".join(texts).strip()
        if joined:
            return joined
    return ""


@app.route("/chat", methods=["POST"])
def chat():
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Invalid JSON payload"}), 400

        raw_message = data.get("message")
        if not isinstance(raw_message, str) or not raw_message.strip():
            return jsonify({"error": "Message is required"}), 400
        user_message = raw_message.strip()

        context = _load_latest_user_context()
        history_block = _format_history(data.get("history"))

        system_instruction = (
            "You are WellAI, a smart, empathetic health assistant. "
            "Provide concise, actionable, evidence-aligned responses in clear bullet points. "
            "If the user describes severe or emergency symptoms, advise seeking immediate medical care."
        )

        prompt_parts = [system_instruction]
        if context:
            prompt_parts.append(
                f"User health profile:\n{json.dumps(context, indent=2)}"
            )
        if history_block:
            prompt_parts.append(f"Recent conversation:\n{history_block}")
        prompt_parts.append(f"User: {user_message}\nAI:")
        prompt = "\n\n".join(prompt_parts)

        model = genai.GenerativeModel(MODEL_NAME)
        response = model.generate_content(prompt)
        reply = _extract_reply_text(response)
        if not reply:
            return jsonify({"error": "Unable to generate a response right now. Please rephrase your question."}), 502

        return jsonify({"reply": reply})
    except Exception as e:
        print("Chatbot Error:", e)
        return jsonify({"error": str(e)}), 500


@app.route("/")
def home():
    return jsonify({"status": "success", "message": "Gemini chatbot API is running."})


if __name__ == "__main__":
    port = int(os.getenv("CHATBOT_PORT", 5002))
    app.run(host="0.0.0.0", port=port, debug=True)
