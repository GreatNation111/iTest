"""Non-destructive backup of all MongoDB collections and PostgreSQL tables.

Dumps every MongoDB collection using bson.json_util and every PostgreSQL table
into backups/pre_prd2_migration_<timestamp>/ with a manifest.json recording
exact document/row counts for verification before any migration runs.
"""
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from bson import json_util
from dotenv import load_dotenv
from pymongo import MongoClient
from sqlalchemy import create_engine, inspect, text

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))


def _json_default(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    return str(obj)


def _normalize_pg_uri(uri: str) -> str:
    for old in ('postgresql+pg8000://', 'postgresql+psycopg://', 'postgresql://'):
        if uri.startswith(old):
            return 'postgresql+psycopg2://' + uri[len(old):]
    return uri


def main():
    ts = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    out_dir = os.path.join(root, 'backups', f'pre_prd2_migration_{ts}')
    mongo_dir = os.path.join(out_dir, 'mongodb')
    pg_dir = os.path.join(out_dir, 'postgres')
    os.makedirs(mongo_dir, exist_ok=True)
    os.makedirs(pg_dir, exist_ok=True)

    manifest = {
        'created_at_utc': datetime.utcnow().isoformat(),
        'mongodb': {},
        'postgres': {},
    }

    mongo_uri = os.environ.get('MONGODB_URI')
    if not mongo_uri:
        raise RuntimeError('MONGODB_URI is not set')

    client = MongoClient(mongo_uri)
    try:
        mdb = client.get_database()
    except Exception:
        mdb = client.get_database('itest')

    for col_name in sorted(mdb.list_collection_names()):
        docs = list(mdb[col_name].find({}))
        manifest['mongodb'][col_name] = len(docs)
        with open(os.path.join(mongo_dir, f'{col_name}.json'), 'w', encoding='utf-8') as f:
            f.write(json_util.dumps(docs, indent=2))

    pg_uri = _normalize_pg_uri(os.environ.get('POSTGRES_URI', ''))
    if not pg_uri:
        raise RuntimeError('POSTGRES_URI is not set')

    engine = create_engine(pg_uri, future=True)
    insp = inspect(engine)
    with engine.connect() as conn:
        for table_name in sorted(insp.get_table_names()):
            result = conn.execute(text(f'SELECT * FROM "{table_name}"'))
            rows = [dict(row._mapping) for row in result]
            manifest['postgres'][table_name] = len(rows)
            with open(os.path.join(pg_dir, f'{table_name}.json'), 'w', encoding='utf-8') as f:
                json.dump(rows, f, indent=2, default=_json_default)

    with open(os.path.join(out_dir, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=2)

    print(f'Backup complete: {out_dir}')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
