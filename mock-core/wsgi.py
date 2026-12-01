from app import create_app
from app.realtime import socketio  # noqa: F401  (gunicorn sirve `app`; Socket.IO ya está montado sobre él)

app = create_app()
