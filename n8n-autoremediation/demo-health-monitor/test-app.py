from flask import Flask, jsonify
import logging
import os

app = Flask(__name__)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

SERVER_NAME = os.environ.get("SERVER_NAME", "unknown")
PORT = int(os.environ.get("PORT", 5000))

@app.route('/')
def home():
    return jsonify({"message": f"{SERVER_NAME} is running", "port": PORT})

@app.route('/health')
def health():
    logger.info(f"{SERVER_NAME} - Health check OK")
    return jsonify({"status": "healthy", "server": SERVER_NAME}), 200

if __name__ == '__main__':
    logger.info(f"Starting {SERVER_NAME} on port {PORT}...")
    app.run(host='0.0.0.0', port=PORT)
