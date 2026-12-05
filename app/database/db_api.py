from datetime import datetime
import json
import uuid

from . import db_util as db
from flask_login import current_user


class ErpKeyAlreadyLinked(Exception):
    def __init__(self, item_id):
        super().__init__(item_id)
        self.item_id = str(item_id)

class ItemNotFound(Exception):
    pass

######################
# ERP LINK FUNCTIONS #
######################

# Link a UCLA ERP item number to an item. Returns the item_id the number is
# linked to afterwards: item_id itself, or another item if it was already taken.
def insert_erp_link(erp_key, item_id):
    db_connection = db.get_data_db()
    cursor = db_connection.cursor()

    cursor.execute("""
        INSERT OR IGNORE INTO item_erp_link (erp_key, item_id, date)
        VALUES(?, ?, ?)""", (
            str(erp_key).strip(),
            str(item_id).strip(),
            int(datetime.now().timestamp())
        ))
    inserted = cursor.rowcount

    db_connection.commit()
    cursor.close()

    if inserted:
        db_audit.insert_item_audit_event(item_id, "Linked ERP item number.", "", {'erp_key': str(erp_key).strip()})

    return get_item_id_for_erp_key(erp_key)

# Link an ERP item number to an active item and record the audit event in one
# transaction. Linking a number already linked to this item is a no-op.
def link_erp_key_to_item(erp_key, item_id):
    erp_key = str(erp_key).strip()
    item_id = str(item_id).strip()
    db_connection = db.get_data_db()
    cursor = db_connection.cursor()

    try:
        db_connection.execute("BEGIN IMMEDIATE")

        item = cursor.execute("""
            SELECT item_id, deleted FROM item WHERE item_id=?""", (
                item_id,
        )).fetchone()
        if item is None or item[1]:
            raise ItemNotFound(item_id)

        existing = cursor.execute("""
            SELECT item_id FROM item_erp_link WHERE erp_key=?""", (
                erp_key,
        )).fetchone()
        if existing:
            linked_item_id = str(existing[0])
            if linked_item_id != item_id:
                raise ErpKeyAlreadyLinked(linked_item_id)
            db_connection.commit()
            return item_id

        now = int(datetime.now().timestamp())
        cursor.execute("""
            INSERT INTO item_erp_link (erp_key, item_id, date)
            VALUES(?, ?, ?)""", (erp_key, item_id, now))
        cursor.execute("""
            INSERT INTO audit (date, type, id, user, event, before, after)
            VALUES(?, 'ITEM', ?, ?, 'Linked ERP item number.', ?, ?)""", (
                now,
                item_id,
                str(db.get_username(current_user)),
                '',
                json.dumps({'erp_key': erp_key}),
        ))
        db_connection.commit()
        return item_id
    except Exception:
        db_connection.rollback()
        raise
    finally:
        cursor.close()
        db_connection.close()

# Get the item_id an ERP item number is linked to (None if it is not linked)
def get_item_id_for_erp_key(erp_key):
    result = None
    cursor = db.get_data_db().cursor()

    query_results = cursor.execute("""
        SELECT item_id FROM item_erp_link WHERE erp_key=?""", (
            str(erp_key).strip(),
    ))

    for row in query_results:
        result = str(row[0])

    cursor.close()
    return result

# Get all ERP item numbers linked to an item
def get_erp_keys_for_item(item_id):
    result = []
    cursor = db.get_data_db().cursor()

    query_results = cursor.execute("""
        SELECT erp_key FROM item_erp_link WHERE item_id=? ORDER BY erp_key""", (
            str(item_id).strip(),
    ))

    for row in query_results:
        result.append(str(row[0]))

    cursor.close()
    return result

# Create an item and its first ERP link in one transaction. This deliberately
# does not call the legacy item/link helpers because each helper commits its
# own connection.
def create_item_with_erp_link(erp_key, category_id, name, location, quantity_active, subcategory_id):
    db_connection = db.get_data_db()
    cursor = db_connection.cursor()

    try:
        db_connection.execute("BEGIN IMMEDIATE")

        existing = cursor.execute("""
            SELECT item_id FROM item_erp_link WHERE erp_key=?""", (
                str(erp_key).strip(),
        )).fetchone()
        if existing:
            raise ErpKeyAlreadyLinked(existing[0])

        category = cursor.execute("""
            SELECT name, deleted FROM category WHERE category_id=?""", (
                str(category_id).strip(),
        )).fetchone()
        if category is None or category[1]:
            raise ValueError("Unknown category_id.")

        subcategory = cursor.execute("""
            SELECT subcategory_id, name, deleted FROM subcategory
            WHERE subcategory_id=? AND category_id=?""", (
                str(subcategory_id).strip(),
                str(category_id).strip(),
        )).fetchone()
        if subcategory is None or subcategory[2]:
            raise ValueError("Unknown subcategory_id for this category.")

        item_id = str(uuid.uuid4())
        now = int(datetime.now().timestamp())
        cursor.execute("""
            INSERT INTO item (
                item_id, category_id, name, location, quantity_active,
                quantity_expired, notes_public, url, deleted, notes_private,
                subcategory_id
            ) VALUES(?, ?, ?, ?, ?, 0, '', '', 0, '', ?)""", (
            item_id,
            str(category_id).strip(),
            str(name).strip(),
            str(location).strip(),
            int(quantity_active),
            str(subcategory_id).strip(),
        ))
        cursor.execute("""
            INSERT INTO item_erp_link (erp_key, item_id, date)
            VALUES(?, ?, ?)""", (
            str(erp_key).strip(),
            item_id,
            now,
        ))

        item_after = {
            'id': item_id,
            'category_id': str(category_id),
            'category_name': str(category[0]),
            'category_status': int(category[1]),
            'name': str(name).strip(),
            'location': str(location).strip(),
            'quantity_active': int(quantity_active),
            'quantity_expired': 0,
            'notes_public': '',
            'url': '',
            'deleted': False,
            'notes_private': '',
            'subcategory': {
                'id': str(subcategory[0]),
                'category_id': str(category_id),
                'category_name': str(category[0]),
                'name': str(subcategory[1]),
                'deleted': int(subcategory[2]),
            },
        }
        audit_user = str(db.get_username(current_user))
        cursor.execute("""
            INSERT INTO audit (date, type, id, user, event, before, after)
            VALUES(?, 'ITEM', ?, ?, 'Created item.', ?, ?)""", (
            now,
            item_id,
            audit_user,
            '',
            json.dumps(item_after),
        ))
        cursor.execute("""
            INSERT INTO audit (date, type, id, user, event, before, after)
            VALUES(?, 'ITEM', ?, ?, 'Linked ERP item number.', ?, ?)""", (
            now,
            item_id,
            audit_user,
            '',
            json.dumps({'erp_key': str(erp_key).strip()}),
        ))
        db_connection.commit()
        return item_id
    except Exception:
        db_connection.rollback()
        raise
    finally:
        cursor.close()
        db_connection.close()

#########################
# API REQUEST FUNCTIONS #
#########################

# Get what is stored for a request: a dict with kind, fingerprint, status (0 while
# it runs or if it never finished) and body, or None if the request_id is new
def get_api_request(request_id):
    result = None
    cursor = db.get_data_db().cursor()

    query_results = cursor.execute("""
        SELECT kind, fingerprint, status, body FROM api_request WHERE request_id=?""", (
            str(request_id).strip(),
    ))

    for row in query_results:
        result = {
            'kind': row[0],
            'fingerprint': row[1],
            'status': int(row[2]),
            'body': json.loads(row[3]),
        }

    cursor.close()
    return result

# Claim a request_id before its write starts (status 0). Returns False if the
# request_id was already there.
def start_api_request(request_id, kind, fingerprint):
    db_connection = db.get_data_db()
    cursor = db_connection.cursor()

    cursor.execute("""
        INSERT OR IGNORE INTO api_request (request_id, kind, fingerprint, status, body, date)
        VALUES(?, ?, ?, 0, 'null', ?)""", (
            str(request_id).strip(),
            str(kind),
            str(fingerprint),
            int(datetime.now().timestamp())
        ))
    started = cursor.rowcount == 1

    db_connection.commit()
    cursor.close()
    return started

# Store the answer to a finished write, so that a retry gets the same answer back
def finish_api_request(request_id, status, body):
    db_connection = db.get_data_db()
    cursor = db_connection.cursor()

    cursor.execute("""
        UPDATE api_request SET status=?, body=? WHERE request_id=?""", (
            int(status),
            json.dumps(body),
            str(request_id).strip()
        ))

    db_connection.commit()
    cursor.close()

# Forget a write that was refused (it changed nothing), so it can be sent again
def drop_api_request(request_id):
    db_connection = db.get_data_db()
    cursor = db_connection.cursor()

    cursor.execute("""
        DELETE FROM api_request WHERE request_id=? AND status=0""", (
            str(request_id).strip(),
    ))

    db_connection.commit()
    cursor.close()
