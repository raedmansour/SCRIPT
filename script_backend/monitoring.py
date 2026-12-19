"""SCRIPT-local monitoring preferences for stable catalog identities."""
from .db import decode, encode


def preference(connection,key):
    row=connection.execute('SELECT value FROM settings WHERE name=?',('monitor:'+key,)).fetchone()
    return bool(decode(row[0])) if row else True


def save_preference(connection,key,enabled):
    connection.execute('INSERT INTO settings(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',('monitor:'+key,encode(enabled)))


def season_key(work,season):
    return f'{work}:season:{season}'


def item_state(connection,work,season,item):
    own=preference(connection,item) if season is not None else preference(connection,work)
    parent=preference(connection,work) and (season is None or preference(connection,season_key(work,season)))
    return {'monitored':own,'effective_monitored':own and parent}


def file_monitored(connection,file_id):
    rows=connection.execute('SELECT i.* FROM media_links l JOIN media_items i ON i.id=l.item_id WHERE l.file_id=? AND i.available=1',(file_id,)).fetchall()
    return bool(rows) and all(item_state(connection,r['work_id'],r['season'],r['id'])['effective_monitored'] for r in rows)
