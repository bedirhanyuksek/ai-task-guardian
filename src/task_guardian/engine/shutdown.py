"""Honest Safe Shutdown report generation."""

from task_guardian.core.enums import CompletionOutcome
from task_guardian.core.models import Checkpoint, ShutdownReport


def build_shutdown_report(checkpoint: Checkpoint, *, resume_command: str = "") -> ShutdownReport:
    """Build an honest, verifiable ShutdownReport from the latest Checkpoint."""
    completed_count = len(checkpoint.completed_steps)
    pending_count = len(checkpoint.pending_steps)
    tests_passed = checkpoint.verification.tests_passed if checkpoint.verification else 0
    tests_failed = checkpoint.verification.tests_failed if checkpoint.verification else 0
    files_saved = len(checkpoint.modified_files)

    if pending_count == 0 and tests_failed == 0:
        outcome = CompletionOutcome.COMPLETED
        headline = (
            f"Mevcut oturum {checkpoint.checkpoint_id} noktasında güvenli şekilde tamamlandı."
        )
        honest_note = (
            "Görev kapsamındaki tüm adımlar tamamlandı ve doğrulandı. "
            "Yarım kalan zorunlu işlem bulunmuyor."
        )
        mandatory_pending = 0
    elif tests_failed > 0:
        outcome = CompletionOutcome.FAILED_SAFE_SHUTDOWN
        headline = (
            f"Mevcut oturum {checkpoint.checkpoint_id} noktasında başarısız testler "
            "nedeniyle güvenli şekilde durduruldu."
        )
        honest_note = (
            f"Tamamlanamayan {pending_count} adım ve {tests_failed} başarısız test var. "
            "Tüm güvenli değişiklikler ve devam talimatları kaydedildi."
        )
        mandatory_pending = pending_count + tests_failed
    else:
        outcome = CompletionOutcome.PARTIAL_SAFE_SHUTDOWN
        headline = (
            f"Mevcut kota/kaynak sınırları nedeniyle görev {checkpoint.checkpoint_id} "
            "noktasında güvenli şekilde durduruldu."
        )
        honest_note = (
            f"Görev tam olarak bitirilemedi ({pending_count} bekleyen adım kaldı). "
            "Ancak tüm güvenli değişiklikler, checkpoint ve devam talimatları kaydedildi."
        )
        mandatory_pending = pending_count

    if checkpoint.resource_snapshot.provider_name == "mock":
        headline = "[Simulation] " + headline
        honest_note = "Simülasyon sonucu. " + honest_note
    elif any(not s.verification_required for s in checkpoint.completed_steps) and not pending_count:
        honest_note = "Adımlar tamamlandı. Her adım için doğrulama zorunlu değildi."

    details_lines = [
        f"Tamamlanan görevler: {completed_count}",
        f"Bekleyen görevler: {pending_count}",
        f"Başarılı testler: {tests_passed}",
        f"Başarısız testler: {tests_failed}",
        f"Kaydedilen dosyalar: {files_saved}",
        f"Son checkpoint: {checkpoint.checkpoint_id}",
    ]
    if checkpoint.completed_steps:
        details_lines.append("Tamamlanan adımlar:")
        for step in checkpoint.completed_steps:
            details_lines.append(f"  - {step.step_id}: {step.title}")
    if checkpoint.pending_steps:
        details_lines.append("Kalan / öncelikli adımlar:")
        for step in checkpoint.pending_steps:
            details_lines.append(f"  - {step.step_id}: {step.title} [{step.status.value}]")
    if checkpoint.mode_transitions:
        details_lines.append("Mod geçişleri:")
        for transition in checkpoint.mode_transitions:
            details_lines.append(f"  - {transition}")
    if checkpoint.next_recommended_action:
        details_lines.append(f"Sonraki önerilen adım: {checkpoint.next_recommended_action}")

    details = "\n".join(details_lines)

    return ShutdownReport(
        session_id=checkpoint.session_id,
        checkpoint_id=checkpoint.checkpoint_id,
        outcome=outcome,
        completed_tasks=completed_count,
        pending_tasks=pending_count,
        tests_passed=tests_passed,
        tests_failed=tests_failed,
        files_saved=files_saved,
        mandatory_pending_actions=mandatory_pending,
        headline=headline,
        details=details,
        honest_status_note=honest_note,
        resume_command=resume_command or f"guardian resume --checkpoint {checkpoint.checkpoint_id}",
    )
