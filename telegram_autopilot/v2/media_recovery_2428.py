"""Bound repeated preparation failure without permitting text-only publication."""

def permanent_required_media(retryable, classification, attempt, legacy_attempts, failure_codes):
    return (not retryable or classification == 'permanent' or legacy_attempts >= 4
            or (set(failure_codes) == {'MEDIA_ENGINE_FILE_SIZE'} and attempt >= 2))
