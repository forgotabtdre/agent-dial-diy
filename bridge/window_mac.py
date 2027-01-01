"""The app's window on macOS: the page from connections.py in a window of its own, not a browser.

AppKit is only touched on the main thread here; off it, macOS 27 ends the app."""
import logging

import objc
from AppKit import (NSAlert, NSApp, NSBackingStoreBuffered, NSMakeRect, NSMenu, NSMenuItem, NSObject, NSWindow,
                    NSWindowStyleMaskClosable, NSWindowStyleMaskMiniaturizable, NSWindowStyleMaskResizable,
                    NSWindowStyleMaskTitled)
from Foundation import NSURL, NSURLRequest

_webkit = {}
objc.loadBundle("WebKit", _webkit, "/System/Library/Frameworks/WebKit.framework")      # saves a dependency
# WebKit hands the page's confirm() to the window with a block for the answer: void (^)(BOOL).
objc.registerMetaDataForSelector(
    b"NSObject", b"webView:runJavaScriptConfirmPanelWithMessage:initiatedByFrame:completionHandler:",
    {"arguments": {5: {"callable": {"retval": {"type": b"v"}, "arguments": {0: {"type": b"^v"}, 1: {"type": b"Z"}}}}}})

log = logging.getLogger("agent-dial")
_main = None        # kept: AppKit does not hold on to a delegate


class _Main(NSObject):
    """The app's delegate and the window's."""
    window = None
    url = ""
    busy = staticmethod(lambda: False)

    def show_(self, _):
        if self.window is None:
            frame = NSMakeRect(0, 0, 960, 760)
            style = (NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
                     | NSWindowStyleMaskResizable)
            self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                frame, style, NSBackingStoreBuffered, False)
            self.window.setReleasedWhenClosed_(False)
            self.window.setTitle_("Agent Dial")
            self.window.setDelegate_(self)
            self.page = _webkit["WKWebView"].alloc().initWithFrame_(frame)
            self.page.setUIDelegate_(self)
            self.window.setContentView_(self.page)
            self.window.center()
        if not self.window.isVisible():
            self.page.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(self.url)))
        NSApp.setActivationPolicy_(0)        # in the Dock and Cmd+Tab while the window is open
        if self.window.isMiniaturized():
            self.window.deminiaturize_(None)
        self.window.makeKeyAndOrderFront_(None)
        NSApp.activateIgnoringOtherApps_(True)
        size = self.window.frame().size
        log.info("window shown, %d x %d", size.width, size.height)

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_completionHandler_(self, _view, text, _frame, answer):
        """The page's confirm(). Without this WebKit always answers no, and nothing could be flashed."""
        alert = NSAlert.alloc().init()
        alert.setMessageText_(text)
        for title in ("Cancel", "Continue"):        # the first is what Return presses
            alert.addButtonWithTitle_(title)
        answer(alert.runModal() == 1001)            # NSAlertSecondButtonReturn

    def applicationShouldTerminate_(self, _app):
        return 0 if self.busy() else 1       # Quit in the Dock: not while firmware is being written

    def windowWillClose_(self, _):
        self.page.loadHTMLString_baseURL_("", None)      # or the page goes on, and keeps the dial in practice
        NSApp.setActivationPolicy_(1)        # back to the menu bar only

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _app, _visible):
        self.show_(None)
        return False


def start(url, busy):
    """Once, on the main thread, before NSApp runs."""
    global _main
    _main = _Main.alloc().init()
    _main.url, _main.busy = url, busy
    NSApp.setDelegate_(_main)
    bar = NSMenu.alloc().init()
    for title, rows in (("Agent Dial", (("Close Window", "performClose:", "w"),)),
                        ("Edit", (("Undo", "undo:", "z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
                                  ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")))):
        menu = NSMenu.alloc().initWithTitle_(title)
        for row in rows:
            menu.addItemWithTitle_action_keyEquivalent_(*row)
        top = NSMenuItem.alloc().init()
        top.setSubmenu_(menu)
        bar.addItem_(top)
    NSApp.setMainMenu_(bar)


def show():
    """Open the window or bring it forward. From any thread."""
    _main.performSelectorOnMainThread_withObject_waitUntilDone_("show:", None, False)
