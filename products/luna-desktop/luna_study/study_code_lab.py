"""Fail-closed placeholder until the isolated Study Code Lab is ported.

The upstream CodeLab executes learner code and depends on the MASTER execution
gate and Windows sandbox. LUNA must not run it in-process or silently weaken
those controls, so this placeholder exposes a clear unavailable state.
"""
class StudyCodeLabUnavailable(RuntimeError):
    pass


class CodeLab:
    def __init__(self, *args, **kwargs):
        raise StudyCodeLabUnavailable(
            "مختبر البرمجة الدراسي غير متاح بعد: يلزم نقل بوابة التنفيذ المعزولة واختبار Windows Sandbox."
        )
