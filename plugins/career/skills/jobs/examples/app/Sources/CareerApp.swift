import SwiftUI

@main
struct CareerApp: App {
    @State private var store = AppStore()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(store)
                .onOpenURL { store.handle(url: $0) }
        }
    }
}

struct RootView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        @Bindable var store = store
        Group {
            if store.pairing == nil {
                NavigationStack { PairingView() }
            } else {
                TabView(selection: $store.tab) {
                    InboxView()
                        .tabItem { Label("Inbox", systemImage: "tray") }
                        .tag(AppStore.Tab.inbox)
                        .accessibilityIdentifier("tab.inbox")
                    QuestionsView()
                        .tabItem { Label("Questions", systemImage: "questionmark.bubble") }
                        .tag(AppStore.Tab.questions)
                        .badge(store.openQuestionCount)
                        .accessibilityIdentifier("tab.questions")
                    NavigationStack { ChatView() }
                        .tabItem { Label("Chat", systemImage: "bubble.left.and.bubble.right") }
                        .tag(AppStore.Tab.chat)
                }
                .sheet(isPresented: $store.showPairing) {
                    NavigationStack { PairingView() }
                }
                // The badge is the point of the tab: keep the count fresh whenever the app comes forward.
                .task {
                    await store.refreshQuestions()
                }
                .onChange(of: scenePhase) { _, phase in
                    if phase == .active { Task { await store.refreshQuestions() } }
                }
            }
        }
        .overlay(alignment: .top) {
            if let toast = store.toast {
                ToastView(toast: toast)
                    .padding(.horizontal)
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.easeInOut(duration: 0.2), value: store.toast)
    }
}
