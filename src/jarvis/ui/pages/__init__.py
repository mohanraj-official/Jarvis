"""Pages shown in the main window. Registered in :func:`register_default_pages`."""

from jarvis.ui.page_registry import PageRegistry, PageSpec


def register_default_pages(registry: PageRegistry) -> None:
    from jarvis.ui.pages.assistant import AssistantPage
    from jarvis.ui.pages.models import ModelsPage
    from jarvis.ui.pages.settings import SettingsPage
    from jarvis.ui.pages.system_monitor import SystemMonitorPage
    from jarvis.ui.pages.tasks import TasksPage

    registry.register(
        PageSpec(
            "assistant", "Assistant", "assistant", "Assistant", AssistantPage, shortcut="Ctrl+1"
        )
    )
    registry.register(PageSpec("tasks", "Tasks", "tasks", "Work", TasksPage, shortcut="Ctrl+2"))
    registry.register(
        PageSpec(
            "monitor", "System Monitor", "monitor", "System", SystemMonitorPage, shortcut="Ctrl+3"
        )
    )
    registry.register(PageSpec("models", "Models", "cpu", "System", ModelsPage, shortcut="Ctrl+4"))
    registry.register(
        PageSpec("settings", "Settings", "settings", "System", SettingsPage, shortcut="Ctrl+,")
    )
