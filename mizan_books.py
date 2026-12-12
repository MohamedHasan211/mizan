"""mizan_books -- الكتب اللي محتاجها ومش متاحة بشكل مشروع.

قايمة منفصلة عن المراجع: عنوان، طبعة، مؤلف، ليه محتاجها، وأولوية. هو اللي
بيجيب النسخة. الموديول ده مبيعملش شبكة أصلاً: مفيش شراء، مفيش بحث عن نسخة
من كتاب مدفوع، ومفيش أي محاولة تعدّي حجب.
"""
import datetime
import json
import os

import mizan_refs

PRIORITIES = {1: "عاجل", 2: "مهم", 3: "لما يبقى فيه وقت"}
FIELDS = ("title", "edition", "author", "why")


def store_path():
    return os.path.join(mizan_refs.data_dir(), "books.json")


def load():
    path = store_path()
    if not os.path.isfile(path):
        return {"version": 1, "books": []}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {"version": 1, "books": []}
    data.setdefault("books", [])
    return data


def save(data):
    path = store_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


def _clean(value):
    return " ".join(str(value or "").split()).strip()


def add(title, author="", edition="", why="", priority=2):
    """Add one book. A title is the only thing that is required."""
    title = _clean(title)
    if not title:
        raise ValueError("الكتاب محتاج عنوان.")
    try:
        priority = int(priority)
    except (TypeError, ValueError):
        priority = 2
    if priority not in PRIORITIES:
        priority = 2
    data = load()
    for book in data["books"]:
        if book["title"].lower() == title.lower():
            book.update({"author": _clean(author) or book.get("author", ""),
                         "edition": _clean(edition) or book.get("edition", ""),
                         "why": _clean(why) or book.get("why", ""),
                         "priority": priority,
                         "updated_at": datetime.datetime.now().isoformat(timespec="seconds")})
            save(data)
            return book, False
    book = {"title": title, "author": _clean(author), "edition": _clean(edition),
            "why": _clean(why), "priority": priority,
            "added_at": datetime.datetime.now().isoformat(timespec="seconds")}
    data["books"].append(book)
    save(data)
    return book, True


def remove(which):
    """Remove by number in the list or by title."""
    data = load()
    books = sorted(data["books"], key=_order)
    target = None
    text = _clean(which)
    if text.isdigit():
        index = int(text) - 1
        if 0 <= index < len(books):
            target = books[index]
    if target is None:
        for book in books:
            if book["title"].lower() == text.lower():
                target = book
                break
    if target is None:
        return None
    data["books"] = [b for b in data["books"] if b is not target]
    save(data)
    return target


def _order(book):
    return (int(book.get("priority") or 2), book.get("added_at") or "", book["title"])


def rows():
    return sorted(load()["books"], key=_order)


def as_markdown():
    books = rows()
    if not books:
        return "مفيش كتب في القايمة."
    out = ["| # | الكتاب | الطبعة | المؤلف | ليه محتاجه | الأولوية |",
           "|---|---|---|---|---|---|"]
    for index, book in enumerate(books, 1):
        out.append("| %d | %s | %s | %s | %s | %s |" % (
            index, book["title"], book.get("edition") or "—", book.get("author") or "—",
            book.get("why") or "—", PRIORITIES.get(int(book.get("priority") or 2), "—")))
    return "\n".join(out)
