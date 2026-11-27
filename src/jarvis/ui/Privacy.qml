import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: window
    width: 660
    height: 560
    minimumWidth: 530
    minimumHeight: 500
    title: "JARVIS — приватность"
    readonly property var settings: privacy.state
    readonly property bool available: settings.ready && !privacy.busy

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        Label { text: "Синтетический источник наблюдений"; font.bold: true }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: "Тестовое приложение demo.exe передаёт идентификатор и, по отдельному разрешению, вымышленный заголовок. История наблюдений не сохраняется. В профиле сохраняются только настройки приватности."
        }
        Label {
            text: privacy.busy ? "Применение…"
                : !settings.ready ? "Мониторинг заблокирован"
                : settings.private ? "Приватный режим · мониторинг выключен"
                : settings.enabled ? "Мониторинг включён" : "Мониторинг выключен"
            font.bold: true
        }
        Label { Layout.fillWidth: true; wrapMode: Text.Wrap; text: settings.notice; visible: text.length > 0 }
        RowLayout {
            Button {
                objectName: "consentButton"
                enabled: window.available
                text: settings.consent ? "Отозвать согласие"
                    : settings.review ? "Исключения проверены · дать согласие" : "Дать согласие"
                onClicked: privacy.command(settings.consent ? "revoke" : "grant", "")
            }
            Button {
                objectName: "monitorButton"
                enabled: window.available && settings.consent && !settings.private
                text: settings.enabled ? "Пауза" : "Включить мониторинг"
                onClicked: privacy.command(settings.enabled ? "pause" : "enable", "")
            }
        }
        Button {
            enabled: window.available
            text: settings.private ? "Выйти из приватного режима" : "Включить приватный режим"
            onClicked: privacy.command(settings.private ? "private_off" : "private_on", "")
        }
        CheckBox {
            objectName: "titlePermission"
            enabled: window.available
            text: "Разрешить чтение синтетических заголовков"
            checked: settings.titles
            nextCheckState: function() { return this.checkState }
            onClicked: privacy.command(settings.titles ? "titles_off" : "titles_on", "")
        }
        Label { text: "Исключения приложений" }
        RowLayout {
            Layout.fillWidth: true
            TextField { id: rule; Layout.fillWidth: true; placeholderText: "Идентификатор, например demo.exe"; maximumLength: 256 }
            Button {
                text: "Добавить"
                enabled: window.available && rule.text.trim().length > 0
                onClicked: privacy.command("exclude", rule.text)
            }
        }
        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: settings.rules
            delegate: RowLayout {
                required property string modelData
                width: ListView.view.width
                Label { Layout.fillWidth: true; elide: Text.ElideRight; textFormat: Text.PlainText; text: modelData }
                Button { text: "Удалить"; enabled: window.available; onClicked: privacy.command("include", modelData) }
            }
        }
        RowLayout {
            Button { objectName: "sampleButton"; text: "Тестовое наблюдение"; enabled: window.available; onClicked: privacy.command("sample", "") }
            Label { text: settings.sample }
        }
        Button { text: "Выход"; onClicked: Qt.quit() }
    }
}
