COLORS = {
    "background": "#F5F7FB",
    "surface": "#FFFFFF",
    "surface_alt": "#F8F9FC",
    "primary": "#5B5CE2",
    "primary_hover": "#4D4ED1",
    "primary_soft": "#ECECFF",
    "nav": "#172033",
    "nav_hover": "#232D43",
    "text": "#1B2333",
    "muted": "#6F788A",
    "subtle": "#9BA3B2",
    "border": "#E4E7EE",
    "success": "#179A69",
    "success_soft": "#E7F7F0",
    "warning": "#C67916",
    "warning_soft": "#FFF3DF",
    "danger": "#D64F5F",
    "danger_soft": "#FDECEF",
}


STYLESHEET = f"""
* {{
    font-family: "Microsoft YaHei UI", "Segoe UI";
    color: {COLORS["text"]};
}}
QMainWindow, QWidget#Root {{
    background: {COLORS["background"]};
}}
QFrame#Sidebar {{
    background: {COLORS["nav"]};
    border: none;
}}
QLabel#BrandName {{
    color: white;
    font-size: 18px;
    font-weight: 700;
}}
QLabel#BrandCaption, QLabel#NavSection {{
    color: #8E98AC;
}}
QLabel#NavSection {{
    font-size: 11px;
    font-weight: 600;
    padding: 6px 12px 2px 12px;
}}
QPushButton#NavButton {{
    text-align: left;
    color: #BEC5D3;
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 14px;
}}
QPushButton#NavButton:hover {{
    color: white;
    background: {COLORS["nav_hover"]};
}}
QPushButton#NavButton:checked {{
    color: white;
    background: {COLORS["primary"]};
    font-weight: 600;
}}
QFrame#PrivacyCard {{
    background: #202A40;
    border-radius: 10px;
}}
QLabel#PrivacyTitle {{
    color: white;
    font-weight: 600;
}}
QLabel#PrivacyText {{
    color: #9AA4B8;
    font-size: 11px;
}}
QLabel#PageTitle {{
    font-size: 28px;
    font-weight: 700;
    color: {COLORS["text"]};
}}
QLabel#PageSubtitle {{
    font-size: 13px;
    color: {COLORS["muted"]};
}}
QLabel#SectionTitle {{
    font-size: 16px;
    font-weight: 700;
}}
QLabel#Muted {{
    color: {COLORS["muted"]};
}}
QLabel#PillSuccess {{
    color: {COLORS["success"]};
    background: {COLORS["success_soft"]};
    border-radius: 14px;
    padding: 6px 11px;
    font-weight: 600;
}}
QLabel#PillNeutral {{
    color: {COLORS["muted"]};
    background: #EEF1F6;
    border-radius: 14px;
    padding: 6px 11px;
}}
QFrame#Card, QFrame#ToolCard, QFrame#TaskPanel, QFrame#OptionsCard {{
    background: {COLORS["surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 12px;
}}
QFrame#ToolCard:hover {{
    border: 1px solid #B9BAF7;
    background: #FEFEFF;
}}
QLabel#ToolBadge {{
    color: {COLORS["primary"]};
    background: {COLORS["primary_soft"]};
    border-radius: 10px;
    font-size: 18px;
    font-weight: 700;
}}
QLabel#ToolTitle {{
    font-size: 15px;
    font-weight: 700;
}}
QLabel#ToolDescription {{
    color: {COLORS["muted"]};
    font-size: 12px;
}}
QFrame#DropZone {{
    background: {COLORS["surface_alt"]};
    border: 2px dashed #C9CEDA;
    border-radius: 12px;
}}
QFrame#DropZone[dragActive="true"] {{
    background: {COLORS["primary_soft"]};
    border-color: {COLORS["primary"]};
}}
QPushButton {{
    min-height: 34px;
    border-radius: 8px;
    padding: 0 14px;
    background: {COLORS["surface"]};
    border: 1px solid {COLORS["border"]};
}}
QPushButton:hover {{
    background: {COLORS["surface_alt"]};
    border-color: #C8CDD8;
}}
QPushButton:pressed {{
    background: #EEF0F5;
}}
QPushButton:disabled {{
    color: {COLORS["subtle"]};
    background: #F1F3F6;
}}
QPushButton#PrimaryButton {{
    color: white;
    background: {COLORS["primary"]};
    border: none;
    font-weight: 700;
    min-height: 40px;
}}
QPushButton#PrimaryButton:hover {{
    background: {COLORS["primary_hover"]};
}}
QPushButton#DangerTextButton {{
    color: {COLORS["danger"]};
    border: none;
    background: transparent;
}}
QToolButton {{
    border: none;
    background: transparent;
    color: {COLORS["muted"]};
    padding: 4px 8px;
}}
QToolButton:hover {{
    color: {COLORS["primary"]};
    background: {COLORS["primary_soft"]};
    border-radius: 6px;
}}
QLineEdit, QComboBox, QSpinBox {{
    min-height: 36px;
    padding: 0 10px;
    background: white;
    border: 1px solid {COLORS["border"]};
    border-radius: 8px;
    selection-background-color: {COLORS["primary"]};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid {COLORS["primary"]};
}}
QComboBox::drop-down {{
    border: none;
    width: 28px;
}}
QListWidget#FileList {{
    background: white;
    border: 1px solid {COLORS["border"]};
    border-radius: 10px;
    padding: 6px;
    outline: none;
}}
QListWidget#FileList::item {{
    min-height: 42px;
    border-radius: 7px;
    padding: 4px 8px;
}}
QListWidget#FileList::item:selected {{
    color: {COLORS["text"]};
    background: {COLORS["primary_soft"]};
}}
QProgressBar {{
    min-height: 6px;
    max-height: 6px;
    border: none;
    border-radius: 3px;
    background: #E9EBF2;
    text-align: center;
}}
QProgressBar::chunk {{
    background: {COLORS["primary"]};
    border-radius: 3px;
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    width: 10px;
    background: transparent;
}}
QScrollBar::handle:vertical {{
    min-height: 28px;
    background: #C9CED8;
    border-radius: 5px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QFrame#Toast {{
    background: {COLORS["nav"]};
    border-radius: 9px;
}}
QLabel#ToastText {{
    color: white;
    padding: 9px 14px;
}}
"""
