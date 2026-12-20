import AppKit
@preconcurrency import WebKit

// Only our bundled, in-memory page can talk to the question handler.
final class StudyWindow: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    var window: NSWindow!
    var page: WKWebView!
    var busy = false
    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        menu.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle:"退出 Learn Code",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        appItem.submenu=appMenu
        let editItem=NSMenuItem()
        menu.addItem(editItem)
        let edit=NSMenu(title:"编辑")
        for (title,command,key) in [("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle:title,action:NSSelectorFromString(command),keyEquivalent:key)
        }
        editItem.submenu=edit
        NSApp.mainMenu=menu
        let config = WKWebViewConfiguration()
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "codeTrail")
        page = WKWebView(frame: .zero, configuration: config)
        page.navigationDelegate = self
        window = NSWindow(contentRect: NSRect(x:0,y:0,width:1200,height:780),
                          styleMask:[.titled,.closable,.resizable,.miniaturizable], backing:.buffered, defer:false)
        window.title = "Learn Code · 本地阅读"
        window.isReleasedWhenClosed = false
        window.contentView = page
        if let frame = NSScreen.main?.visibleFrame {
            window.setContentSize(NSSize(width:min(1260,frame.width*0.94),height:min(850,frame.height*0.88)))
        }
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard let html=String(data:data,encoding:.utf8),!html.isEmpty else { NSApp.terminate(nil);return }
        page.loadHTMLString(html,baseURL:nil)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool { true }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url?.absoluteString == "about:blank" ? .allow : .cancel)
    }
    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?,String?) -> Void) {
        guard message.webView === page, message.frameInfo.isMainFrame, !busy,
              let item=message.body as? [String:String],
              let question=item["question"], let snippet=item["snippet"],
              question.utf8.count <= 4000, snippet.utf8.count <= 48000,
              let input=try? JSONSerialization.data(withJSONObject:["question":question,"snippet":snippet]) else {
            replyHandler(nil,"请等待上一个回答，或缩短问题。");return
        }
        busy=true
        DispatchQueue.global(qos:.userInitiated).async {
            let task=Process(), source=Pipe(), output=Pipe()
            task.executableURL=URL(fileURLWithPath:CommandLine.arguments[1])
            task.arguments=[CommandLine.arguments[2]]
            task.standardInput=source;task.standardOutput=output
            var result:String?
            do {
                try task.run()
                try source.fileHandleForWriting.write(contentsOf:input)
                try source.fileHandleForWriting.close()
                let bytes=output.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                if task.terminationStatus==0 {result=String(data:bytes,encoding:.utf8)}
            } catch {}
            let value=result
            DispatchQueue.main.async {
                self.busy=false
                if let text=value {replyHandler(text,nil)} else {replyHandler(nil,"本地助手未能启动。")}
            }
        }
    }
}
let app=NSApplication.shared
let delegate=StudyWindow()
app.delegate=delegate
app.setActivationPolicy(.regular)
app.run()
