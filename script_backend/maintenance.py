"""Offline SQLite backup and restore operations for an operator-controlled directory."""
import argparse
from pathlib import Path
import sqlite3
import os
from getpass import getpass

from .db import Database, MIGRATIONS, now, save_setting
from .jobs import ProcessLock
from .service import transition
from .accounts import Accounts


def backup(directory, destination, include_encrypted=False):
    db = Database(directory)
    if not db.path.is_file():
        raise ValueError('Existing database required')
    lock = ProcessLock(db.directory)
    lock.acquire()
    try:
        db.initialize()
        db.backup(destination,include_credentials=include_encrypted)
    finally:
        lock.release()


def restore(source, directory):
    db = Database(directory)
    lock = ProcessLock(db.directory)
    lock.acquire()
    try:
        if db.path.exists():
            raise ValueError('Restore requires a new data directory')
        original = sqlite3.connect(Path(source).resolve(strict=True).as_uri()+'?mode=ro',uri=True)
        try:
            version=original.execute('PRAGMA user_version').fetchone()[0]
            if not 1<=version<=len(MIGRATIONS) or original.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                raise ValueError('Invalid backup')
            fd=os.open(db.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
            destination=sqlite3.connect(db.path)
            try:
                original.backup(destination)
            finally:
                destination.close()
        finally:
            original.close()
        db.initialize()
        with db.transaction(True) as connection:
            connection.execute('DELETE FROM sessions')
            save_setting(connection,'restore_billing_hold',now()[:7])
            # An older backup may predate an external request. Do not run
            # restored queued work until the owner checks the missing interval.
            for row in connection.execute("SELECT id FROM jobs WHERE state='queued'").fetchall():
                transition(connection,row['id'],'awaiting-authorization','restored_backup')
    finally:
        lock.release()
    return db


def recover_account(directory, username, password, confirmation):
    db=Database(directory)
    if not db.path.is_file():
        raise ValueError('Existing database required')
    lock=ProcessLock(db.directory)
    lock.acquire()
    try:
        db.initialize()
        Accounts(db).recover(username,password,confirmation)
    finally:
        lock.release()


def main():
    parser=argparse.ArgumentParser(description='Offline SCRIPT storage maintenance')
    commands=parser.add_subparsers(dest='command',required=True)
    save=commands.add_parser('backup')
    save.add_argument('directory',type=Path)
    save.add_argument('destination',type=Path)
    save.add_argument('--include-encrypted',action='store_true')
    load=commands.add_parser('restore')
    load.add_argument('source',type=Path)
    load.add_argument('directory',type=Path)
    recover=commands.add_parser('recover-account',help='Migrate or recover the owner on the stopped local host')
    recover.add_argument('directory',type=Path)
    recover.add_argument('username')
    args=parser.parse_args()
    if args.command=='backup':
        backup(args.directory,args.destination,args.include_encrypted)
    elif args.command=='restore':
        restore(args.source,args.directory)
    else:
        password=getpass('New owner password: ')
        confirmation=getpass('Confirm password: ')
        recover_account(args.directory,args.username,password,confirmation)
        print('Owner account updated. Previous sessions revoked.')


if __name__=='__main__':
    main()
