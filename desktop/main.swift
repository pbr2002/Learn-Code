import AppKit
@preconcurrency import WebKit

final class Workspace: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandlerWithReply, NSWindowDelegate {
    var window: NSWindow!
    var view: WKWebView!
    var folder: URL?
    private let changeSession = UUID().uuidString.replacingOccurrences(of:"-",with:"").lowercased()
    var busy = false
    var chatBusy = false
    var chatProcess: Process?
    var chatIdentifier: String?
    var chatStopping = false
    var loginProcess: Process?
    var mapProcess: Process?
    var mapCancelRequested = false

    func applicationDidFinishLaunching(_ note: Notification) {
        let menu = NSMenu()
        func submenu(_ title: String, _ entries: [(String,String,String)]) {
            let item=NSMenuItem(), sub=NSMenu(title:title)
            menu.addItem(item)
            item.submenu=sub
            for (label,selector,key) in entries {
                sub.addItem(withTitle:label,action:NSSelectorFromString(selector),keyEquivalent:key)
            }
        }
        submenu("Learn Code",[("退出 Learn Code","terminate:","q")])
        submenu("编辑",[("撤销","undo:","z"),("重做","redo:","Z"),("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")])
        NSApp.mainMenu=menu
        let config=WKWebViewConfiguration()
        config.userContentController.addScriptMessageHandler(self,contentWorld:.page,name:"desk")
        config.websiteDataStore = .nonPersistent()
        view=WKWebView(frame:.zero,configuration:config)
        view.navigationDelegate=self
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:1280,height:800),styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.title="Learn Code"
        window.contentView=view
        window.delegate=self
        window.isReleasedWhenClosed=false
        window.minSize=NSSize(width:900,height:580)
        if let r=NSScreen.main?.visibleFrame {
            window.setContentSize(NSSize(width:min(1440,r.width*0.94),height:min(900,r.height*0.9)))
        }
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        if let file=Bundle.main.url(forResource:"desk",withExtension:"html"),
           let html=try? String(contentsOf:file,encoding:.utf8) {
            view.loadHTMLString(html,baseURL:nil)
        } else {
            let alert=NSAlert()
            alert.messageText="缺少 Learn Code 界面文件。请重新构建应用。"
            alert.runModal()
            NSApp.terminate(nil)
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    // Closing the last window also asks AppKit to terminate. Confirm only once.
    private var closing = false
    private var confirmingExit = false
    func windowShouldClose(_ sender:NSWindow)->Bool {
        return confirmExit()
    }
    func applicationShouldTerminate(_ sender:NSApplication)->NSApplication.TerminateReply {
        return confirmExit() ? .terminateNow : .terminateCancel
    }
    private func confirmExit()->Bool {
        if closing {return mapProcess == nil}
        if confirmingExit {return false}
        confirmingExit=true
        defer {confirmingExit=false}
        if chatBusy || (busy && loginProcess == nil && mapProcess == nil) {
            NSSound.beep()
            return false
        }
        if mapProcess != nil && !mapCancelRequested {
            let alert=NSAlert()
            alert.messageText="正在生成项目导图，要退出吗？"
            alert.informativeText="退出将停止本次生成。已保存的学习记录会保留。"
            alert.addButton(withTitle:"继续等待")
            alert.addButton(withTitle:"取消生成并退出")
            guard alert.runModal() == .alertSecondButtonReturn else {return false}
        }
        if window.isDocumentEdited {
            let a=NSAlert()
            a.messageText="放弃尚未保存的编辑？"
            a.addButton(withTitle:"继续编辑")
            a.addButton(withTitle:"放弃并退出")
            if a.runModal() != .alertSecondButtonReturn {return false}
        }
        closing=true
        cancelMap()
        cancelLogin()
        // Keep the event loop alive while Python stops and reaps its workers.
        // The bridge completion re-enters terminate without prompting again.
        return mapProcess == nil
    }
    private func cancelMap() {
        guard !mapCancelRequested, let p=mapProcess, p.isRunning else {return}
        mapCancelRequested=true
        p.terminate()
    }
    func cancelLogin() {
        if let p=loginProcess,p.isRunning {p.terminate()}
    }
    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,
                 decisionHandler:@escaping(WKNavigationActionPolicy)->Void) {
        decisionHandler(action.request.url?.absoluteString=="about:blank" ? .allow : .cancel)
    }
    func userContentController(_ controller:WKUserContentController,didReceive message:WKScriptMessage,
                               replyHandler:@escaping(Any?,String?)->Void) {
        guard message.webView === view, message.frameInfo.isMainFrame,
              var item=message.body as? [String:Any], let action=item["action"] as? String else {
            replyHandler(nil,"无效请求");return
        }
        if action=="dirty" {
            window.isDocumentEdited=(item["value"] as? Bool)==true
            replyHandler("{}",nil);return
        }
        if action=="cancel_login" {
            cancelLogin()
            replyHandler("{\"data\":{}}",nil);return
        }
        if action=="cancel_map" {
            cancelMap()
            replyHandler("{\"data\":{}}",nil);return
        }
        if action=="stop_chat" {
            let identifier=item["chatRequest"] as? String
            guard let p=chatProcess,identifier != nil,identifier == chatIdentifier,p.isRunning else {
                replyHandler("{\"data\":{\"stopped\":false}}",nil);return
            }
            if !chatStopping {
                chatStopping=true
                p.terminate()
            }
            replyHandler("{\"data\":{\"stopped\":true}}",nil);return
        }
        let chatAction = ["chat_optimize","ask","propose","project_ask","project_propose","project_propose_auto","continue_project"].contains(action)
        if chatAction && action != "chat_optimize" {item["chat_workflow_required"]=true}
        guard !busy && !closing && !(chatAction && chatBusy) else {replyHandler(nil,"请等上一步完成。");return}
        // One-window, in-memory authorization. A reopened preview cannot replay it.
        item.removeValue(forKey:"native_change_session")
        if action=="project_propose_auto" || action=="apply_auto_ticket" || action=="undo_auto_batch" {
            item["native_change_session"]=changeSession
        }
        if action=="apply_auto_ticket" || action=="undo_auto_batch" {
            guard !chatBusy else {replyHandler(nil,"请等 Codex 执行结束。");return}
        }
        let candidate:URL?
        if action=="choose" {
            let chooser=NSOpenPanel()
            chooser.canChooseDirectories=true
            chooser.canChooseFiles=false
            chooser.prompt="打开项目"
            chooser.message="打开有权使用的代码目录。选中的改动和课程保留在这台 Mac。"
            guard chooser.runModal() == .OK, let chosen=chooser.url else {
                replyHandler("{\"data\":null}",nil);return
            }
            candidate=chosen.resolvingSymlinksInPath()
            item["action"]="scan"
        } else {candidate=nil}
        // Only the native chooser can grant access to the workspace.
        item["root"]=(candidate ?? folder)?.path ?? ""
        guard let input=try? JSONSerialization.data(withJSONObject:item), input.count<4_000_000,
              let script=Bundle.main.url(forResource:"desk",withExtension:"py") else {
            replyHandler(nil,"内容过大或组件缺失。");return
        }
        let task=Process(), source=Pipe(), output=Pipe()
        task.executableURL=URL(fileURLWithPath:"/usr/bin/python3")
        task.arguments=["-E","-s","-B",script.path]
        task.currentDirectoryURL=script.deletingLastPathComponent()
        task.standardInput=source
        // Immediate cancellation can close the read end during the first write.
        _ = fcntl(source.fileHandleForWriting.fileDescriptor,F_SETNOSIGPIPE,1)
        task.standardOutput=output
        task.standardError=FileHandle.nullDevice
        do {try task.run()}
        catch {replyHandler(nil,"无法启动本地助手。");return}
        let chatID = chatAction && (item["chat_stream"] as? Bool)==true ? item["chatRequest"] as? String : nil
        if chatAction {chatBusy=true;chatProcess=task;chatIdentifier=chatID;chatStopping=false} else {busy=true}
        if action=="switch_account" || action=="stream_login" || action=="probe_login" {loginProcess=task}
        if action=="map_enhance" {mapProcess=task;mapCancelRequested=false}
        DispatchQueue.global(qos:.userInitiated).async {
            var result:String?
            do {
                try source.fileHandleForWriting.write(contentsOf:input)
                try source.fileHandleForWriting.close()
                var data=Data()
                let reader=output.fileHandleForReading
                if action=="map_enhance" || chatID != nil {
                    // NDJSON frames can span pipe reads. Only pass data to the page.
                    while true {
                        let chunk=reader.availableData
                        if chunk.isEmpty {break}
                        data.append(chunk)
                        while let end=data.firstIndex(of:10) {
                            let line=Data(data[..<end])
                            data.removeSubrange(...end)
                            if let frame=try? JSONSerialization.jsonObject(with:line) as? [String:Any],
                               action=="map_enhance", let progress=frame["progress"] as? [String:Any] {
                                DispatchQueue.main.async {
                                    guard self.mapProcess === task, !self.mapCancelRequested else {return}
                                    self.view.callAsyncJavaScript("window.mapProgress?.(state)",
                                        arguments:["state":progress],in:nil,in:.page,completionHandler:nil)
                                }
                            } else if let id=chatID,
                                      let frame=try? JSONSerialization.jsonObject(with:line) as? [String:Any],
                                      frame["chatPreview"] != nil {
                                guard (action=="ask" || action=="project_ask"),
                                      (item["source_consent"] as? Bool)==true,
                                      let text=frame["chatPreview"] as? String,!text.isEmpty,text.count<=800 else {continue}
                                DispatchQueue.main.async {
                                    guard self.chatProcess === task,!self.chatStopping else {return}
                                    self.view.callAsyncJavaScript("window.codexPublicPreview?.(id,text)",
                                        arguments:["id":id,"text":text],in:nil,in:.page,completionHandler:nil)
                                }
                            } else if let id=chatID,
                                      let frame=try? JSONSerialization.jsonObject(with:line) as? [String:Any],
                                      frame["chatProgress"] != nil {
                                guard let phase=frame["chatProgress"] as? String,
                                      ["preparing","source_context","text_context","connecting","waiting","running",
                                       "read_started","read_finished","read_failed","tool_started","tool_finished","tool_failed",
                                       "turn_finished","validating","reused_result","stream_fallback","project_list","project_search","project_read","project_sources_delivered"].contains(phase) else {continue}
                                DispatchQueue.main.async {
                                    guard self.chatProcess === task,!self.chatStopping else {return}
                                    self.view.callAsyncJavaScript("window.codexProgress?.(id,phase)",
                                        arguments:["id":id,"phase":phase],in:nil,in:.page,completionHandler:nil)
                                }
                            } else {result=String(data:line,encoding:.utf8)}
                        }
                    }
                } else {
                    data=reader.readDataToEndOfFile()
                }
                task.waitUntilExit()
                if task.terminationStatus != 0 {result=nil}
                else if !data.isEmpty {result=String(data:data,encoding:.utf8)}
            } catch {
                try? source.fileHandleForWriting.close()
                if task.isRunning {task.terminate()}
                task.waitUntilExit()
                result=nil
            }
            let reply=result
            // Keep the old native root on a failed scan, just like the page.
            let opened:URL?
            if let candidate=candidate, let raw=reply?.data(using:.utf8),
               let envelope=try? JSONSerialization.jsonObject(with:raw) as? [String:Any],
               let project=envelope["data"] as? [String:Any],
               let files=project["files"] as? [String], !files.isEmpty {
                opened=candidate
            } else {opened=nil}
            DispatchQueue.main.async {
                if chatAction {
                    let stopped=self.chatStopping
                    self.chatBusy=false;self.chatProcess=nil;self.chatIdentifier=nil;self.chatStopping=false
                    if let text=reply {replyHandler(text,nil)}
                    else if stopped {replyHandler("{\"data\":{\"cancelled\":true}}",nil)}
                    else {replyHandler(nil,"Codex 请求未完成。请检查网络或本机工具后重试。")}
                    return
                }
                self.busy=false
                if let opened=opened {self.folder=opened}
                self.loginProcess=nil
                let cancelled=action=="map_enhance" && self.mapCancelRequested
                self.mapProcess=nil
                self.mapCancelRequested=false
                if self.closing {
                    replyHandler("{\"data\":{\"cancelled\":true}}",nil)
                    NSApp.terminate(nil)
                }
                else if let text=reply {replyHandler(text,nil)}
                else if cancelled {replyHandler("{\"data\":{\"cancelled\":true}}",nil)}
                else if action=="map_enhance" {replyHandler(nil,"本机分析意外中断，请重新确认范围后继续。")}
                else {replyHandler(nil,"无法启动本地助手。请确认已安装 Apple 命令行工具。")}
            }
        }
    }
}
let app=NSApplication.shared
let mainWindow=Workspace()
app.delegate=mainWindow
app.setActivationPolicy(.regular)
app.run()
