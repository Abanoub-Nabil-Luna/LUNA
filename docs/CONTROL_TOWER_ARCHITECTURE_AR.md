# المعمارية التنفيذية — LUNA Control Tower

## القرار الأساسي

Control Tower تطبيق مستقل عن LUNA AI OS، يبدأ كنواة Python تعتمد على مكتبات Python القياسية وSQLite. لا يحتاج خادمًا أو Docker أو API مدفوعًا في أول إصدار.

## الطبقات

1. **Domain / Policy:** قواعد حالات المهام، تصنيف البيانات، الأهلية، الحصص، والموافقات.
2. **Application Services:** إنشاء المشاريع والمهام والتسليمات والمراجعات وتسجيل الأحداث.
3. **Persistence:** SQLite مع Foreign Keys وWAL وترحيلات Schema واضحة.
4. **Adapters:** CLI أولًا، ثم PySide6 Desktop UI، ثم تكامل Git للقراءة فقط.
5. **Audit:** سجل للأفعال المؤثرة والقرارات، دون تخزين الأسرار.

## تدفق التسليم اليدوي

`Task → Provider Eligibility Check → Data Policy Check → Prepared Handoff → User Sends Manually → User Records Response → Review → Approval`

لا يتصل النظام بمواقع النماذج ولا يقرأ جلسات المتصفح ولا يرسل الرسائل نيابة عن المستخدم.

## مكونات النواة

- Project Registry
- Task State Machine
- Provider Registry
- Handoff Manager
- Artifact Store
- Review Center
- Approval Ledger
- Usage Ledger
- Audit Log

## قيود الإصدار الأول

- لا Browser automation.
- لا Login أو Cookie management.
- لا API keys أو secrets.
- لا إرسال خارجي تلقائي.
- لا تعديل Git أو دمج Pull Requests.
- واجهة CLI مؤقتة؛ واجهة Desktop تأتي بعد ثبات النواة والاختبارات.

## البيئة المستهدفة

Windows 10، Python 3.10 أو أحدث، SQLite المدمجة مع Python. يظل التشغيل المحلي خفيفًا، ولا يثبت Dependencies ثقيلة دون حاجة.
