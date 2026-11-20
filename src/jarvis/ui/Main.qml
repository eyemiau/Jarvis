import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    width: 400
    height: 190
    minimumWidth: 340
    minimumHeight: 165
    title: "JARVIS"

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 12

        Label {
            text: "Мониторинг выключен"
            font.bold: true
        }

        Label {
            objectName: "eventLabel"
            text: "Тестовое событие: " + spikeBridge.eventText
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }

        Button {
            objectName: "sendEventButton"
            text: "Отправить тестовое событие"
            onClicked: spikeBridge.sendNextEvent()
        }
    }
}
