"""Input cleaning shared by the web forms and the importers."""
from email_validator import EmailNotValidError, validate_email


def clean_text(value, max_length):
    """Collapse whitespace and enforce a length; '' when empty."""
    value = ' '.join((value or '').split())
    if len(value) > max_length:
        raise ValueError(f'must be at most {max_length} characters')
    return value


def clean_email(value):
    """Lower-cased valid address, or None when blank. Raises ValueError."""
    value = (value or '').strip()
    if not value:
        return None
    try:
        return validate_email(value, check_deliverability=False).normalized.lower()
    except EmailNotValidError as ex:
        raise ValueError(f'invalid email address: {ex}') from ex
