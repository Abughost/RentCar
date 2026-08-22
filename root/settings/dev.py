from root.settings.local import *  # noqa: F401,F403

# dev = prodga o'xshash sinov muhiti (staging). DEBUG o'chiq, ALLOWED_HOSTS aniq ko'rsatiladi.
DEBUG = False

ALLOWED_HOSTS = [host.strip() for host in os.getenv('ALLOWED_HOSTS', '').split(',') if host.strip()]
