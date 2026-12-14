"""Dynamic platform configuration & commercial catalog service."""
from datetime import datetime
from flask import g, has_request_context
from app.extensions import db
from app.models import AcademicSession, ExamCategory, PackageDefinition, PlatformSetting


def _load_settings_map() -> dict:
    if has_request_context() and hasattr(g, '_platform_settings_cache'):
        return g._platform_settings_cache
    rows = PlatformSetting.query.all()
    mapping = {r.key: r.value for r in rows}
    if has_request_context():
        g._platform_settings_cache = mapping
    return mapping


def invalidate_settings_cache():
    if has_request_context() and hasattr(g, '_platform_settings_cache'):
        delattr(g, '_platform_settings_cache')


def get_setting(key: str, default=None):
    mapping = _load_settings_map()
    return mapping.get(key, default)


def get_int_setting(key: str, default: int = 0) -> int:
    val = get_setting(key, default)
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def get_bool_setting(key: str, default: bool = False) -> bool:
    val = get_setting(key, default)
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ('1', 'true', 'yes', 'on')
    return bool(val)


def set_setting(key: str, value, actor_id: str | None = None, label: str | None = None,
                category: str | None = None, description: str | None = None):
    row = PlatformSetting.query.filter_by(key=key).first()
    if row is None:
        row = PlatformSetting(
            key=key,
            value=value,
            category=category or 'commercial',
            label=label or key.replace('_', ' ').title(),
            description=description or '',
            updated_by_id=actor_id,
            updated_at=datetime.utcnow(),
        )
        db.session.add(row)
    else:
        row.value = value
        row.updated_by_id = actor_id
        row.updated_at = datetime.utcnow()
        if label is not None:
            row.label = label
        if description is not None:
            row.description = description
    invalidate_settings_cache()
    return row


def get_current_academic_session():
    sess = AcademicSession.query.filter_by(is_current=True, is_active=True).first()
    if sess:
        return sess
    return AcademicSession.query.filter_by(is_active=True).order_by(AcademicSession.id.desc()).first()


def get_active_packages(source: str | None = None, include_drafts: bool = False):
    q = PackageDefinition.query
    if not include_drafts:
        q = q.filter_by(is_active=True)
    if source:
        q = q.filter_by(source=source)
    return q.order_by(PackageDefinition.price_ngn.asc(), PackageDefinition.id.asc()).all()


def get_active_categories():
    return ExamCategory.query.filter_by(is_active=True).order_by(ExamCategory.display_order.asc()).all()
