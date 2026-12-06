// FastShot - SPDX-License-Identifier: GPL-3.0-or-later
// 0.4.0-50: grouped by what you do: taking photos, focus and light, holding the shutter,
// enhancing, video, speed, experimental.
import QtQuick 2.6
import Sailfish.Silica 1.0

Page {
    id: page

    property var cfg    // ConfigurationGroup from CameraPage
    property string keysStatus: ""
    property string cameraInfo: ""
    property string gpuStatus: ""
    readonly property var modes: ["off", "auto", "lowlight", "vivid", "subtle", "document"]
    readonly property var burstModes: ["single", "best", "stack", "superres", "hdr", "panorama"]
    readonly property var burstLabels: [qsTr("Single"), qsTr("Best of"), qsTr("Stack"),
                                        qsTr("Super-res"), qsTr("HDR"), qsTr("Panorama")]

    allowedOrientations: Orientation.Portrait

    SilicaFlickable {
        anchors.fill: parent
        contentHeight: column.height + Theme.paddingLarge

        PullDownMenu {
            MenuItem {
                text: qsTr("About")
                onClicked: pageStack.push(Qt.resolvedUrl("AboutPage.qml"))
            }
            MenuItem {
                text: qsTr("Camera info")
                onClicked: pageStack.push(Qt.resolvedUrl("CameraInfoPage.qml"), { info: page.cameraInfo })
            }
        }

        Column {
            id: column
            width: parent.width

            PageHeader { title: qsTr("Settings") }

            // ------------------------------------------------------------ taking photos
            SectionHeader { text: qsTr("Taking photos") }

            ComboBox {
                label: qsTr("Photo format")
                currentIndex: page.cfg.aspect === "16:9" ? 1 : 0
                description: qsTr("Also switchable with the format button on the camera screen")
                menu: ContextMenu {
                    MenuItem { text: qsTr("4:3 (whole sensor, 12 MP)"); onClicked: page.cfg.aspect = "4:3" }
                    MenuItem { text: qsTr("16:9 (wide, cropped)"); onClicked: page.cfg.aspect = "16:9" }
                }
            }

            TextSwitch {
                text: qsTr("Full-screen viewfinder")
                checked: page.cfg.fullScreen
                description: checked
                    ? qsTr("The camera picture fills the whole screen. The photo shows a little more at the "
                           + "sides than you see (less with 16:9).")
                    : qsTr("The whole photo is shown, with black bars above and below.")
                onCheckedChanged: page.cfg.fullScreen = checked
            }

            TextSwitch {
                text: qsTr("Volume keys take photos")
                checked: page.cfg.volumeKeys
                description: {
                    var d = qsTr("Vol+ and Vol- (and a camera key, if the phone has one) work as the shutter; "
                                 + "hold for a burst.")
                    if (page.keysStatus !== "" && page.keysStatus !== "ok")
                        d += " " + qsTr("On this phone: %1.").arg(page.keysStatus)
                    return d
                }
                onCheckedChanged: page.cfg.volumeKeys = checked
            }

            // ------------------------------------------------------------ focus and light
            SectionHeader { text: qsTr("Focus and light") }

            TextSwitch {
                text: qsTr("Focus before each shot")
                checked: page.cfg.focusBeforeShot
                description: qsTr("Sharper close-ups and photos in poor light, but a single shot waits for "
                                  + "focus (not in bright light, where continuous focus is enough). "
                                  + "Bursts never wait.")
                onCheckedChanged: page.cfg.focusBeforeShot = checked
            }

            TextSwitch {
                text: qsTr("Focus while touching the shutter")
                enabled: page.cfg.focusBeforeShot
                checked: page.cfg.focusOnTouch
                description: qsTr("Like half-pressing a camera button: focusing starts when you touch the "
                                  + "shutter, the photo is taken when you let go. "
                                  + "The volume keys still shoot at the press.")
                onCheckedChanged: page.cfg.focusOnTouch = checked
            }

            ComboBox {
                label: qsTr("Longest focus wait")
                enabled: page.cfg.focusBeforeShot
                currentIndex: page.cfg.focusWait <= 400 ? 0 : page.cfg.focusWait <= 800 ? 1 : 2
                description: qsTr("After this the photo is taken even if the camera is not sure it is sharp. "
                                  + "Camera info shows how long focusing really takes.")
                menu: ContextMenu {
                    MenuItem { text: qsTr("0.4 s"); onClicked: page.cfg.focusWait = 400 }
                    MenuItem { text: qsTr("0.8 s"); onClicked: page.cfg.focusWait = 800 }
                    MenuItem { text: qsTr("1.2 s"); onClicked: page.cfg.focusWait = 1200 }
                }
            }

            TextSwitch {
                text: qsTr("Focus when raised")
                checked: page.cfg.raiseFocus
                description: qsTr("Lifting the phone from lying flat into a shooting position focuses at once.")
                onCheckedChanged: page.cfg.raiseFocus = checked
            }

            TextSwitch {
                text: qsTr("Steady shot")
                checked: page.cfg.steadyShot
                description: qsTr("After the press the photo is taken the moment the phone stops shaking "
                                  + "(at most 0.7 s later). Sharper, especially in poor light.")
                onCheckedChanged: page.cfg.steadyShot = checked
            }

            ComboBox {
                label: qsTr("Night shot")
                currentIndex: page.cfg.nightFrames >= 5 ? 3 : page.cfg.nightFrames === 4 ? 2
                              : page.cfg.nightFrames === 3 ? 1 : 0
                description: qsTr("In the dark (light sensor under 10 lux) one press takes 2 more photos "
                                  + "than this, keeps the sharpest, lines them up and merges them (moving "
                                  + "things are taken from one photo, no ghosts): less noise, hold still "
                                  + "for about 4 s. Only with Multi-shot: Single. \"N4\" on the shutter "
                                  + "shows it is on.")
                menu: ContextMenu {
                    MenuItem { text: qsTr("Off"); onClicked: page.cfg.nightFrames = 0 }
                    MenuItem { text: qsTr("3 photos"); onClicked: page.cfg.nightFrames = 3 }
                    MenuItem { text: qsTr("4 photos"); onClicked: page.cfg.nightFrames = 4 }
                    MenuItem { text: qsTr("5 photos"); onClicked: page.cfg.nightFrames = 5 }
                }
            }

            TextSwitch {
                text: qsTr("Night shot: take darker, then brighten")
                enabled: page.cfg.nightFrames >= 2
                checked: page.cfg.nightUnder
                description: qsTr("The photos are taken 1 EV darker so lamps and signs keep their detail; "
                                  + "the merge brightens the result again. Off if the camera ignores it "
                                  + "(Camera info shows the darkening it saw).")
                onCheckedChanged: page.cfg.nightUnder = checked
            }

            ComboBox {
                label: qsTr("Brightness")
                currentIndex: page.cfg.evCompensation < -0.3 ? 0 : page.cfg.evCompensation > 1 ? 3
                              : page.cfg.evCompensation > 0.3 ? 2 : 1
                description: qsTr("Exposure correction. Brighter keeps more detail in dark scenes but "
                                  + "lets bright areas burn out sooner.")
                menu: ContextMenu {
                    MenuItem { text: qsTr("Darker (-0.7 EV)"); onClicked: page.cfg.evCompensation = -0.7 }
                    MenuItem { text: qsTr("Normal"); onClicked: page.cfg.evCompensation = 0 }
                    MenuItem { text: qsTr("Brighter (+0.7 EV)"); onClicked: page.cfg.evCompensation = 0.7 }
                    MenuItem { text: qsTr("Much brighter (+1.3 EV)"); onClicked: page.cfg.evCompensation = 1.3 }
                }
            }

            // ------------------------------------------------------------ holding the shutter
            SectionHeader { text: qsTr("Bursts and multi-shot") }

            ComboBox {
                id: burstModeBox
                label: qsTr("One press takes")
                currentIndex: Math.max(0, burstModes.indexOf(page.cfg.burstMode))
                description: currentIndex === 0 ? qsTr("One photo. Hold the shutter for a burst.")
                    : currentIndex === 1 ? qsTr("%1 photos, the sharpest is kept.").arg(page.cfg.burstN)
                    : currentIndex === 2 ? qsTr("%1 photos, averaged for less noise.").arg(page.cfg.burstN)
                    : currentIndex === 3 ? qsTr("%1 photos, upscaled to 2x and averaged for more detail.").arg(page.cfg.burstN)
                    : currentIndex === 4 ? qsTr("%1 photos, merged with tone mapping for high dynamic range.").arg(page.cfg.burstN)
                    : qsTr("Hold the shutter and turn slowly to the left or right. The photos are joined when you let go.")
                menu: ContextMenu {
                    Repeater {
                        model: burstLabels
                        MenuItem { text: modelData }
                    }
                }
                onCurrentIndexChanged: page.cfg.burstMode = burstModes[currentIndex]
            }
            Slider {
                visible: burstModeBox.currentIndex > 0 && burstModeBox.currentIndex < 5
                width: parent.width
                minimumValue: 2
                maximumValue: 5
                stepSize: 1
                value: page.cfg.burstN
                label: qsTr("Frames")
                valueText: value
                onValueChanged: page.cfg.burstN = value
            }

            TextSwitch {
                text: qsTr("Bursts in a hidden folder first")
                checked: page.cfg.burstHidden
                description: qsTr("Burst photos are moved to Pictures/Camera when the burst ends, so the "
                                  + "phone's media indexer does not slow the burst down.")
                onCheckedChanged: page.cfg.burstHidden = checked
            }

            // ------------------------------------------------------------ enhancing
            SectionHeader { text: qsTr("Enhancing") }

            ComboBox {
                label: qsTr("Enhance photos")
                currentIndex: Math.max(0, page.modes.indexOf(page.cfg.enhanceMode))
                description: page.cfg.enhanceMode === "auto"
                             ? qsTr("Every photo is measured and gets the effects it needs")
                             : page.cfg.enhanceMode === "document"
                               ? qsTr("After a shot, set the page's corners; saves the straightened page as JPEG and PDF in Documents")
                               : ""
                menu: ContextMenu {
                    MenuItem { text: qsTr("Off"); onClicked: page.cfg.enhanceMode = "off" }
                    MenuItem { text: qsTr("Smart auto"); onClicked: page.cfg.enhanceMode = "auto" }
                    MenuItem { text: qsTr("Low light"); onClicked: page.cfg.enhanceMode = "lowlight" }
                    MenuItem { text: qsTr("Vivid"); onClicked: page.cfg.enhanceMode = "vivid" }
                    MenuItem { text: qsTr("Subtle"); onClicked: page.cfg.enhanceMode = "subtle" }
                    MenuItem { text: qsTr("Document"); onClicked: page.cfg.enhanceMode = "document" }
                }
            }

            TextSwitch {
                text: qsTr("Keep the original")
                enabled: page.cfg.enhanceMode !== "off"
                checked: page.cfg.keepOriginal
                description: checked ? qsTr("The enhanced copy is saved next to it as …_enhanced.jpg")
                                     : qsTr("The original is replaced by the enhanced photo")
                onCheckedChanged: page.cfg.keepOriginal = checked
            }

            TextSwitch {
                text: qsTr("Enhance on the graphics chip")
                enabled: page.cfg.enhanceMode !== "off"
                checked: page.cfg.gpuEnhance
                description: {
                    var d = qsTr("About a second per photo instead of many, while FastShot is in front. "
                                 + "In the background, or if the graphics chip cannot do it, the processor does it.")
                    if (page.gpuStatus !== "") d += " " + qsTr("On this phone: %1.").arg(page.gpuStatus)
                    return d
                }
                onCheckedChanged: page.cfg.gpuEnhance = checked
            }

            TextSwitch {
                text: qsTr("Show the enhanced look in the viewfinder")
                enabled: page.cfg.enhanceMode !== "off"
                checked: page.cfg.livePreview
                description: qsTr("A preview with the values of the last photo (smart auto) or of the preset. "
                                  + "Uses more battery.")
                onCheckedChanged: page.cfg.livePreview = checked
            }

            TextSwitch {
                text: qsTr("Enhance only while charging")
                enabled: page.cfg.enhanceMode !== "off"
                checked: page.cfg.enhanceWhenCharging
                description: qsTr("Photos wait until the phone is on the charger (with FastShot open). "
                                  + "Otherwise enhancing runs after each shot in the background; photos still "
                                  + "waiting when the app is closed are done after the next start.")
                onCheckedChanged: page.cfg.enhanceWhenCharging = checked
            }

            // ------------------------------------------------------------ video
            SectionHeader { text: qsTr("Video") }

            ComboBox {
                readonly property var values: ["720", "1080", "1440", "2160"]
                label: qsTr("Video size")
                currentIndex: Math.max(0, values.indexOf(page.cfg.videoRes))
                description: page.cfg.streamVideo
                             ? qsTr("Preview-stream video: 1440 (4:3) is its biggest; 4K records as 1080p.")
                             : qsTr("1440 (4:3) is meant for preview-stream video.")
                menu: ContextMenu {
                    MenuItem { text: "720p" }
                    MenuItem { text: "1080p" }
                    MenuItem { text: qsTr("1440 (4:3, 1920×1440)") }
                    MenuItem { text: "4K" }
                }
                onCurrentIndexChanged: page.cfg.videoRes = values[currentIndex]
            }
            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                visible: page.cfg.videoBroken && !page.cfg.streamVideo
                wrapMode: Text.Wrap
                color: Theme.secondaryHighlightColor
                font.pixelSize: Theme.fontSizeExtraSmall
                text: qsTr("Normal recording is off: on this phone the camera's recorder fails to start (a "
                           + "Sailfish bug) and once crashed the app. Try \"Video from the preview stream\" "
                           + "under Experimental instead.")
            }
            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: page.cfg.videoBroken && !page.cfg.streamVideo
                text: qsTr("Try normal video again")
                onClicked: page.cfg.videoBroken = false
            }

            // ------------------------------------------------------------ speed
            SectionHeader { text: qsTr("Speed") }

            ComboBox {
                label: qsTr("Stay ready after leaving")
                currentIndex: page.cfg.keepLoadedSec >= 300 ? 2 : page.cfg.keepLoadedSec >= 120 ? 1 : 0
                description: qsTr("Coming back within this time is almost instant. Meanwhile other apps "
                                  + "cannot use the camera.")
                menu: ContextMenu {
                    MenuItem { text: qsTr("30 seconds"); onClicked: page.cfg.keepLoadedSec = 30 }
                    MenuItem { text: qsTr("2 minutes"); onClicked: page.cfg.keepLoadedSec = 120 }
                    MenuItem { text: qsTr("5 minutes"); onClicked: page.cfg.keepLoadedSec = 300 }
                }
            }

            // ------------------------------------------------------------ experimental
            SectionHeader { text: qsTr("Experimental") }

            TextSwitch {
                text: qsTr("Video from the preview stream")
                checked: page.cfg.streamVideo
                description: qsTr("Records the camera's preview picture (up to 1080p, with sound if the phone "
                                  + "has an AAC encoder) with FastShot's own recorder, bypassing the phone's "
                                  + "broken one. A small picture shows while recording (about 5 per second); the "
                                  + "round button beside the shutter saves a photo from the video. If it crashes "
                                  + "the app, it switches itself off. Camera info shows what was tried.")
                onCheckedChanged: page.cfg.streamVideo = checked
            }

            TextSwitch {
                text: qsTr("Fast burst from the preview stream")
                checked: page.cfg.fastBurst
                description: qsTr("Holding the shutter (with Multi-shot: Single) saves 10 photos a second at "
                                  + "1920×1440 (16:9: 1920×1080) instead of about 1.4 full-size ones. Starts "
                                  + "about 2 s after the hold, with a small, jerky picture on screen. Less "
                                  + "detail and noise reduction than real photos; not enhanced.")
                onCheckedChanged: page.cfg.fastBurst = checked
            }

            TextSwitch {
                text: qsTr("Ultra-wide and tele lenses")
                checked: page.cfg.extraLenses
                description: qsTr("The phone has them, but they are switched off because the front camera "
                                  + "does not work while they are on. With this on, FastShot switches them on "
                                  + "while it uses the back camera, and off for the front camera and when it "
                                  + "closes. Each switch restarts the phone's camera service (a few seconds); "
                                  + "restart FastShot if the lens buttons do not show. Ultra-wide photos may "
                                  + "look yellowish.")
                onCheckedChanged: page.cfg.extraLenses = checked
            }

            TextSwitch {
                text: qsTr("Release camera when switching")
                checked: page.cfg.switchUnload
                description: qsTr("The camera is closed before the other one is opened. "
                                  + "Compare the times in Camera info with this off and on.")
                onCheckedChanged: page.cfg.switchUnload = checked
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                color: Theme.secondaryHighlightColor
                font.pixelSize: Theme.fontSizeExtraSmall
                text: qsTr("Photos and videos are saved to Pictures/Camera. Tap the viewfinder to focus on a "
                           + "point, hold the shutter for a burst.")
            }
        }

        VerticalScrollDecorator {}
    }
}
