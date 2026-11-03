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
                    TodayView()
                        .tabItem { Label("Today",systemImage:"checklist") }
                        .tag(AppStore.Tab.today)
                        .badge(store.todayOpenCount)
                        .accessibilityIdentifier("tab.today")
                    InboxView()
                        .tabItem { Label("Listings", systemImage: "tray") }
                        .tag(AppStore.Tab.inbox)
                        .accessibilityIdentifier("tab.inbox")
                    QuestionsView()
                        .tabItem { Label("Questions", systemImage: "questionmark.bubble") }
                        .tag(AppStore.Tab.questions)
                        .badge(store.openQuestionCount)
                        .accessibilityIdentifier("tab.questions")
                    AppliedView()
                        .tabItem { Label("Applied", systemImage:"paperplane") }
                        .tag(AppStore.Tab.applied)
                    NavigationStack { ChatView() }
                        .tabItem { Label("Chat", systemImage: "bubble.left.and.bubble.right") }
                        .tag(AppStore.Tab.chat)
                }
                .safeAreaInset(edge:.top,spacing:0) {
                    if let update = store.update { UpdateBanner(update:update) }
                }
                .sheet(isPresented: $store.showPairing) {
                    NavigationStack { PairingView() }
                }
                .sheet(item: $store.previewPosting) { posting in
                    NavigationStack { ApplicationPreviewView(posting: posting,confirmOnLoad:store.previewApprovalRequested) }
                }
                .task(id: scenePhase) {
                    while scenePhase == .active && !Task.isCancelled {
                        await store.checkFresh()
                        try? await Task.sleep(for:.seconds(4))
                    }
                }
                // The badge is the point of the tab: keep the count fresh whenever the app comes forward.
                .task {
                    await store.checkFresh()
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
