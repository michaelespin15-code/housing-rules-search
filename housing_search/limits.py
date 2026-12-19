import hashlib
import hmac
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError

NEW_YORK = ZoneInfo("America/New_York")
KEEP_SECONDS = 2 * 24 * 60 * 60
NOT_COUNTED = "ConditionalCheckFailedException"


def new_york_date(now):
    return now.astimezone(NEW_YORK).date().isoformat()


def visitor_hash(salt, address):
    return hmac.new(salt.encode(), address.encode(), hashlib.sha256).hexdigest()[:32]


def count_one(table, key, limit, expires):
    """Add one to a counter unless it already stands at the limit. Any failure other than that raises."""
    if limit < 1:
        return False
    try:
        table.update_item(
            Key={"pk": key},
            UpdateExpression="ADD #used :one SET #expires = :expires",
            ConditionExpression="attribute_not_exists(#used) OR #used < :limit",
            ExpressionAttributeNames={"#used": "used", "#expires": "expires"},
            ExpressionAttributeValues={":one": 1, ":limit": limit, ":expires": expires},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == NOT_COUNTED:
            return False
        raise
    return True


def take(table, visitor, now, salt, per_visitor=20, per_day=200):
    """Count one question. Returns None when allowed, else "visitor" or "day". A counter that cannot be read raises."""
    day = new_york_date(now)
    expires = int(now.timestamp()) + KEEP_SECONDS
    if not count_one(table, f"visitor#{day}#{visitor_hash(salt, visitor)}", per_visitor, expires):
        return "visitor"
    if not count_one(table, f"day#{day}", per_day, expires):
        return "day"
    return None
