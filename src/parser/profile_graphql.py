import logging

from typing import Optional

logger = logging.getLogger(__name__)


def parse_profile_tiles(raw: dict) -> Optional[dict]:
    try:
        data = raw.get("data", raw)
        page = data.get("page", data)
    except AttributeError:
        return None

    page_id = page.get("id") or page.get("pageID") or raw.get("pageID")
    page_name = page.get("name") or page.get("pageName")
    if not page_id:
        return None

    result = {
        "page_id": page_id,
        "page_name": page_name,
        "phone": None,
        "website_url": None,
        "bio": None,
        "category": None,
        "email": None,
        "address": None,
        "hours": None,
        "profile_picture_url": None,
        "cover_photo_url": None,
        "followers_count": None,
        "likes_count": None,
    }

    sections = (
        page.get("profile_tile_sections")
        or page.get("about_profile_tiles")
        or page.get("sections")
        or []
    )

    for section in (sections if isinstance(sections, list) else []):
        edges = section.get("edges") or section.get("tiles") or []
        for edge in edges:
            node = edge.get("node", edge)
            _extract_tile_data(node, result)

    _extract_top_level(page, result)

    return result


def _extract_tile_data(node: dict, result: dict) -> None:
    typename = node.get("__typename", "")
    fields = node.get("fields", node)

    if isinstance(fields, list):
        field_dict = {}
        for f in fields:
            k = f.get("key", f.get("__typename", ""))
            v = f.get("value", f.get("text", f.get("string")))
            field_dict[k] = v
        fields = field_dict

    if not isinstance(fields, dict):
        return

    phone = (
        fields.get("phone")
        or fields.get("Phone")
        or fields.get("phone_number")
        or fields.get("contact_phone")
    )
    if phone:
        result["phone"] = str(phone).strip()

    website = (
        fields.get("websiteUrl")
        or fields.get("website_url")
        or fields.get("website")
        or fields.get("Website")
        or fields.get("externalUrl")
        or fields.get("external_url")
    )
    if website:
        result["website_url"] = str(website).strip()

    bio = (
        fields.get("bio")
        or fields.get("description")
        or fields.get("Bio")
        or fields.get("Description")
        or fields.get("about")
        or fields.get("pageDescription")
    )
    if bio:
        result["bio"] = str(bio).strip()

    category = (
        fields.get("category")
        or fields.get("Category")
        or fields.get("category_name")
        or fields.get("categoryType")
        or node.get("category")
    )
    if category:
        result["category"] = str(category).strip()

    email_addr = (
        fields.get("email")
        or fields.get("Email")
        or fields.get("contact_email")
        or fields.get("email_address")
    )
    if email_addr:
        result["email"] = str(email_addr).strip()

    address_val = (
        fields.get("address")
        or fields.get("Address")
        or fields.get("location")
        or fields.get("street_address")
        or fields.get("fullAddress")
    )
    if address_val:
        if isinstance(address_val, dict):
            parts = [
                address_val.get("street"),
                address_val.get("city"),
                address_val.get("state"),
                address_val.get("zip"),
                address_val.get("country"),
            ]
            address_val = ", ".join(p for p in parts if p)
        result["address"] = str(address_val).strip()

    hours_val = (
        fields.get("hours")
        or fields.get("Hours")
        or fields.get("opening_hours")
        or fields.get("businessHours")
    )
    if hours_val:
        result["hours"] = str(hours_val).strip()


def _extract_top_level(page: dict, result: dict) -> None:
    profile_pic = (
        page.get("profile_picture")
        or page.get("profilePic")
        or page.get("profilePhoto")
        or {}
    )
    if isinstance(profile_pic, dict):
        result["profile_picture_url"] = (
            profile_pic.get("uri")
            or profile_pic.get("url")
            or next(
                (
                    img.get("uri")
                    for img in (profile_pic.get("image") or [])
                    if isinstance(img, dict)
                ),
                None,
            )
        )
    elif isinstance(profile_pic, str):
        result["profile_picture_url"] = profile_pic

    cover = page.get("cover_photo") or page.get("coverPhoto") or {}
    if isinstance(cover, dict):
        result["cover_photo_url"] = cover.get("uri") or cover.get("source")

    followers = (
        page.get("followersCount")
        or page.get("followers_count")
        or page.get("followerCount")
    )
    if followers is not None:
        try:
            result["followers_count"] = int(followers)
        except (ValueError, TypeError):
            pass

    likes = (
        page.get("likesCount")
        or page.get("likes_count")
        or page.get("likeCount")
    )
    if likes is not None:
        try:
            result["likes_count"] = int(likes)
        except (ValueError, TypeError):
            pass

    if not result["bio"]:
        bio = (
            page.get("bio")
            or page.get("description")
            or page.get("aboutText")
            or page.get("pageDescription")
            or page.get("about")
        )
        if bio:
            result["bio"] = str(bio).strip()

    if not result["category"]:
        cat = page.get("category") or page.get("categoryType") or page.get("categoryName")
        if cat:
            result["category"] = str(cat).strip()
