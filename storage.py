"""MongoDB Atlas (database) + Cloudinary (images). Env na ho to local mode (SQLite file + disk) chalta hai."""
import os, zlib, urllib.request

MONGO_URI = os.environ.get('MONGODB_URI', '').strip()
CLD = bool(os.environ.get('CLOUDINARY_URL', '').strip())
_client = None; _local_v = None; DATA = None

def init(data_dir):
    global DATA; DATA = data_dir

def _col():
    global _client
    if _client is None:
        from pymongo import MongoClient
        try:
            import certifi
            _client = MongoClient(MONGO_URI, tlsCAFile=certifi.where(), serverSelectionTimeoutMS=8000)
        except Exception:
            _client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=8000)
    return _client[os.environ.get('MONGODB_DB', 'resultmaker')]['app_db']

# ---------------- database (SQLite file ka snapshot Atlas me)
def pull(path, force=False):
    """Atlas me naya version ho to local /tmp DB file update karo."""
    global _local_v
    if not MONGO_URI: return
    doc = _col().find_one({'_id': 'db'}, {'v': 1} if (_local_v is not None and not force) else None)
    if not doc:
        _local_v = 0
        if not os.path.exists(path): return
        return
    if doc['v'] == _local_v and os.path.exists(path) and not force: return
    if 'data' not in doc: doc = _col().find_one({'_id': 'db'})
    with open(path, 'wb') as f: f.write(zlib.decompress(doc['data']))
    _local_v = doc['v']

def push(path):
    global _local_v
    if not MONGO_URI: return
    data = zlib.compress(open(path, 'rb').read(), 6)
    _local_v = (_local_v or 0) + 1
    from bson.binary import Binary
    _col().replace_one({'_id': 'db'}, {'_id': 'db', 'v': _local_v, 'data': Binary(data)}, upsert=True)

# ---------------- images (Cloudinary)
def _pid(path):
    rel = os.path.relpath(path, DATA).replace('\\', '/')
    return 'resultmaker/' + os.path.splitext(rel)[0], os.path.splitext(rel)[1][1:] or 'jpg'

def put(path):
    if not CLD or not os.path.exists(path): return
    try:
        import cloudinary.uploader
        pid, _ = _pid(path)
        cloudinary.uploader.upload(path, public_id=pid, overwrite=True, invalidate=True, resource_type='image')
    except Exception as e:
        print('Cloudinary upload skipped:', e)

def ensure(path):
    """File local me na ho (naya serverless instance) to Cloudinary se utaar lo."""
    if os.path.exists(path) or not CLD: return path
    try:
        import cloudinary.utils
        pid, ext = _pid(path)
        url = cloudinary.utils.cloudinary_url(pid, format=ext, secure=True)[0]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        urllib.request.urlretrieve(url, path)
    except Exception:
        pass
    return path
