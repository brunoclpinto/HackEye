//
//  HackEyeUITests.swift
//  HackEyeUITests
//
//  Created by Bruno Pinto on 23/02/2026.
//

import XCTest

final class HackEyeUITests: XCTestCase {

    override func setUpWithError() throws {
        // Put setup code here. This method is called before the invocation of each test method in the class.

        // In UI tests it is usually best to stop immediately when a failure occurs.
        continueAfterFailure = false

        // In UI tests it’s important to set the initial state - such as interface orientation - required for your tests before they run. The setUp method is a good place to do this.
    }

    override func tearDownWithError() throws {
        // Put teardown code here. This method is called after the invocation of each test method in the class.
    }

    @MainActor
    func testExample() throws {
        // UI tests must launch the application that they test.
        let app = XCUIApplication()
        app.launch()

        // Use XCTAssert and related functions to verify your tests produce the correct results.
    }

    @MainActor
    func testLaunchPerformance() throws {
        // This measures how long it takes to launch your application.
        measure(metrics: [XCTApplicationLaunchMetric()]) {
            XCUIApplication().launch()
        }
    }
}

final class SettingsTabUITests: XCTestCase {
    override func setUpWithError() throws { continueAfterFailure = false }

    @MainActor
    func testSettingsTabShowsMountFormAndVersionAndKeepsSide() throws {
        let app = XCUIApplication()
        app.launch()
        app.tabBars.buttons["Settings"].tap()

        XCTAssertTrue(app.segmentedControls["settings.location"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.segmentedControls["settings.side"].exists)
        XCTAssertTrue(app.steppers["settings.height"].exists || app.otherElements["settings.height"].exists)
        let version = app.descendants(matching: .any)["settings.version"]
        XCTAssertTrue(version.exists)
        XCTAssertTrue(version.label.hasPrefix("App version "), version.label)
        XCTAssertTrue(version.label.contains(", build "), version.label)
        XCTAssertTrue(version.label.contains(", Lab v"), version.label)

        // Side is the @AppStorage key CaptureSettings.Key.side: a change here survives a relaunch.
        let side = app.segmentedControls["settings.side"]
        side.buttons["Left"].tap()
        XCTAssertTrue(side.buttons["Left"].isSelected)
        app.terminate()
        app.launch()
        app.tabBars.buttons["Settings"].tap()
        XCTAssertTrue(app.segmentedControls["settings.side"].buttons["Left"].isSelected)
        app.segmentedControls["settings.side"].buttons["Center"].tap()
    }
}
