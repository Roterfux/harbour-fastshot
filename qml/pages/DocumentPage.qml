// FastShot - SPDX-License-Identifier: GPL-3.0-or-later
// Document mode: after a shot, the page's corners are guessed and can be dragged; the page
// can be turned. "Next page" keeps the straightened page and goes back to shoot the next;
// "Finish" adds it and writes one PDF of all pages (docscan.py). Pages are DOC_*.jpg.
import QtQuick 2.6
import Sailfish.Silica 1.0

Page {
    id: page

    property string photo: ""
    property var run: null          // function (fn, args, callback): the camera page's callPython
    property var done: null         // function (jpg, finish) after the page is saved
    property int pageNumber: 1      // this page's number in the document
    property int rotation90: 0      // clockwise turn of the page: 0, 90, 180, 270
    property var corners: [0.08, 0.08, 0.92, 0.08, 0.92, 0.92, 0.08, 0.92]   // tl, tr, br, bl
    property bool guessing: true
    property bool working: false
    property string error: ""

    allowedOrientations: Orientation.Portrait

    Component.onCompleted: run("camworker.doc_corners", [photo], function (c) {
        if (c && c.length === 8) page.corners = c
        page.guessing = false
    })

    function setCorner(i, fx, fy) {
        var c = corners.slice()
        c[2 * i] = Math.max(0, Math.min(1, fx))
        c[2 * i + 1] = Math.max(0, Math.min(1, fy))
        corners = c
    }

    function save(finish) {
        working = true
        error = ""
        run("camworker.doc_page", [photo, corners, rotation90], function (r) {
            page.working = false
            if (!r || r[0] === "") {
                page.error = qsTr("Could not save: %1").arg(r ? r[1] : "?")
                return
            }
            if (page.done) page.done(r[0], finish)
            pageStack.pop()
        })
    }

    PageHeader {
        id: header
        title: qsTr("Document, page %1").arg(page.pageNumber)
        description: page.guessing ? qsTr("Looking for the page…") : qsTr("Drag the corners onto the page")
    }

    Item {
        id: area
        anchors { top: header.bottom; bottom: buttons.top; left: parent.left; right: parent.right
                  margins: Theme.paddingLarge * 2 }
        // Turning shows the page as it will be saved; handles keep working (mapToItem follows)
        rotation: page.rotation90
        scale: page.rotation90 % 180 === 0 ? 1
               : Math.min(width / Math.max(1, height), height / Math.max(1, width))
        Behavior on rotation { RotationAnimation { duration: 200; direction: RotationAnimation.Clockwise } }

        Image {
            id: img
            anchors.fill: parent
            source: page.photo !== "" ? "file://" + page.photo : ""
            fillMode: Image.PreserveAspectFit
            autoTransform: true
            asynchronous: true
            sourceSize { width: 1500; height: 1500 }
        }

        // The photo's painted rectangle inside the Image
        readonly property real px: (img.width - img.paintedWidth) / 2
        readonly property real py: (img.height - img.paintedHeight) / 2
        readonly property real pw: Math.max(1, img.paintedWidth)
        readonly property real ph: Math.max(1, img.paintedHeight)

        Canvas {
            id: outline
            anchors.fill: parent
            visible: img.status === Image.Ready
            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                var c = page.corners
                ctx.beginPath()
                for (var i = 0; i < 4; ++i) {
                    var x = area.px + c[2 * i] * area.pw, y = area.py + c[2 * i + 1] * area.ph
                    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y)
                }
                ctx.closePath()
                ctx.fillStyle = Qt.rgba(0.2, 0.6, 1, 0.2)
                ctx.fill()
                ctx.lineWidth = 4
                ctx.strokeStyle = "#4FC3F7"
                ctx.stroke()
            }
            Connections {
                target: page
                onCornersChanged: outline.requestPaint()
            }
            Connections {
                target: img
                onPaintedWidthChanged: outline.requestPaint()
                onPaintedHeightChanged: outline.requestPaint()
            }
        }

        Repeater {
            model: 4
            delegate: Rectangle {
                id: handle
                visible: img.status === Image.Ready && !page.guessing
                width: Theme.itemSizeSmall
                height: width
                radius: width / 2
                x: area.px + page.corners[2 * index] * area.pw - width / 2
                y: area.py + page.corners[2 * index + 1] * area.ph - height / 2
                color: drag.pressed ? Theme.highlightColor : Qt.rgba(1, 1, 1, 0.35)
                border { width: 3; color: "#4FC3F7" }
                MouseArea {
                    id: drag
                    anchors.fill: parent
                    anchors.margins: -Theme.paddingLarge        // easier to grab
                    preventStealing: true
                    onPositionChanged: {
                        var p = mapToItem(area, mouse.x, mouse.y)
                        page.setCorner(index, (p.x - area.px) / area.pw, (p.y - area.py) / area.ph)
                    }
                }
            }
        }

        BusyIndicator {
            anchors.centerIn: parent
            size: BusyIndicatorSize.Large
            running: page.working || page.guessing || img.status === Image.Loading
        }
    }

    Column {
        id: buttons
        anchors { bottom: parent.bottom; bottomMargin: Theme.paddingLarge; left: parent.left; right: parent.right }
        spacing: Theme.paddingMedium

        Label {
            x: Theme.horizontalPageMargin
            width: parent.width - 2 * Theme.horizontalPageMargin
            visible: page.error !== ""
            text: page.error
            color: Theme.errorColor
            wrapMode: Text.Wrap
            font.pixelSize: Theme.fontSizeSmall
        }

        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: Theme.paddingLarge
            Button {
                text: qsTr("⟳ Turn")
                enabled: !page.working
                onClicked: page.rotation90 = (page.rotation90 + 90) % 360
            }
            Button {
                text: qsTr("Whole photo")
                enabled: !page.working
                onClicked: page.corners = [0, 0, 1, 0, 1, 1, 0, 1]
            }
        }

        // The buttons share the width (two Silica buttons side by side are too wide otherwise)
        Row {
            id: saveRow
            x: Theme.horizontalPageMargin
            width: parent.width - 2 * Theme.horizontalPageMargin
            spacing: Theme.paddingMedium
            readonly property real buttonWidth: (width - spacing) / 2
            readonly property bool ready: !page.working && !page.guessing && img.status === Image.Ready
            Button {
                width: saveRow.buttonWidth
                preferredWidth: saveRow.buttonWidth
                text: qsTr("Next page")
                enabled: saveRow.ready
                onClicked: page.save(false)
            }
            Button {
                width: saveRow.buttonWidth
                preferredWidth: saveRow.buttonWidth
                text: page.pageNumber > 1 ? qsTr("Finish (%1 pages)").arg(page.pageNumber) : qsTr("Finish")
                enabled: saveRow.ready
                onClicked: page.save(true)
            }
        }
    }
}
