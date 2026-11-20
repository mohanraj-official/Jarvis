"""Pages shown in the main window. Registered in :func:`register_default_pages`."""

from jarvis.ui.page_registry import PageRegistry, PageSpec


def register_default_pages(registry: PageRegistry) -> None:
    from jarvis.ui.pages.activity import ActivityPage
    from jarvis.ui.pages.agents import AgentsPage
    from jarvis.ui.pages.assistant import AssistantPage
    from jarvis.ui.pages.automation import AutomationPage
    from jarvis.ui.pages.code import CodePage
    from jarvis.ui.pages.memory import MemoryPage
    from jarvis.ui.pages.models import ModelsPage
    from jarvis.ui.pages.permissions import PermissionsPage
    from jarvis.ui.pages.projects import ProjectsPage
    from jarvis.ui.pages.settings import SettingsPage
    from jarvis.ui.pages.system_monitor import SystemMonitorPage
    from jarvis.ui.pages.tasks import TasksPage
    from jarvis.ui.pages.voice import VoicePage

    registry.register(
        PageSpec(
            "assistant", "Assistant", "assistant", "Assistant", AssistantPage, shortcut="Ctrl+1"
        )
    )
    registry.register(PageSpec("tasks", "Tasks", "tasks", "Work", TasksPage, shortcut="Ctrl+2"))
    registry.register(
        PageSpec("automation", "Automation", "app", "Work", AutomationPage, shortcut="Ctrl+7")
    )
    registry.register(
        PageSpec("memory", "Memory", "bookmark", "Work", MemoryPage, shortcut="Ctrl+8")
    )
    registry.register(
        PageSpec("projects", "Projects", "folder", "Work", ProjectsPage, shortcut="Ctrl+9")
    )
    registry.register(PageSpec("code", "Code", "code", "Work", CodePage))
    registry.register(PageSpec("agents", "Agents", "menu", "Work", AgentsPage, capability="agents"))
    registry.register(
        PageSpec(
            "monitor", "System Monitor", "monitor", "System", SystemMonitorPage, shortcut="Ctrl+3"
        )
    )
    registry.register(PageSpec("voice", "Voice", "mic", "System", VoicePage, shortcut="Ctrl+0"))
    registry.register(PageSpec("models", "Models", "cpu", "System", ModelsPage, shortcut="Ctrl+4"))
    registry.register(
        PageSpec(
            "permissions", "Permissions", "shield", "System", PermissionsPage, shortcut="Ctrl+5"
        )
    )
    registry.register(
        PageSpec("activity", "Activity", "log", "System", ActivityPage, shortcut="Ctrl+6")
    )
    registry.register(
        PageSpec("settings", "Settings", "settings", "System", SettingsPage, shortcut="Ctrl+,")
    )
