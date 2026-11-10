import re

from django.core.exceptions import ValidationError


class PasswordComplexityValidator:
    """Requires at least one lowercase letter, one uppercase letter and one
    special character (anything that is not a letter or a digit)."""

    def validate(self, password, user=None):
        missing = []
        if not re.search(r'[a-z]', password):
            missing.append('a lowercase letter')
        if not re.search(r'[A-Z]', password):
            missing.append('an uppercase letter')
        if not re.search(r'[^A-Za-z0-9]', password):
            missing.append('a special character')
        if missing:
            raise ValidationError(
                'Your password must contain ' + ', '.join(missing) + '.',
                code='password_too_simple',
            )

    def get_help_text(self):
        return 'Your password must have lowercase and uppercase letters, and a special character.'
