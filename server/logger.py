import logging
import sys


class HealthCheckFilter(logging.Filter):
    def filter(self, record):
        msg = record.getMessage()
        if '/api/health' in msg and ('200' in msg or '204' in msg):
            return False
        return True


class _Fmt(logging.Formatter):
    _F = {
        logging.DEBUG:   '%(asctime)s [DEBUG] %(name)s: %(message)s',
        logging.INFO:    '%(asctime)s [INFO]  %(name)s: %(message)s',
        logging.WARNING: '%(asctime)s [WARN]  %(name)s: %(message)s',
        logging.ERROR:   '%(asctime)s [ERROR] %(name)s: %(message)s',
    }
    def format(self, record):
        f = self._F.get(record.levelno, self._F[logging.INFO])
        return logging.Formatter(f, datefmt='%Y-%m-%d %H:%M:%S').format(record)


def setup_logging(level=logging.INFO):
    root = logging.getLogger()
    if any(isinstance(getattr(h, 'formatter', None), _Fmt) for h in root.handlers):
        return
    root.setLevel(level)
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(_Fmt())
    root.addHandler(h)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('openai').setLevel(logging.WARNING)
    logging.getLogger('uvicorn.access').addFilter(HealthCheckFilter())


def get_logger(name):
    return logging.getLogger(name)
