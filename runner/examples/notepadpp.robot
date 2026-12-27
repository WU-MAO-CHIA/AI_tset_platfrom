*** Settings ***
Documentation     使用獨立的 Notepad++ 視窗編輯測試檔，再從磁碟確認儲存內容。
# FlaUI 6 只接受相對截圖路徑。省略 screenshot_dir 會使用 Robot 的輸出目錄。
Library           FlaUILibrary    uia=UIA3    screenshot_on_failure=True
Library           OperatingSystem
Test Timeout      60 seconds

*** Variables ***
${EXE}         %{NOTEPADPP_EXE=C:\\Program Files\\Notepad++\\notepad++.exe}
${WINDOW}      /Window[@ClassName='Notepad++']
${EXPECTED}    hello from autotest

*** Test Cases ***
Notepad++ Edits And Saves Text
    File Should Exist    ${EXE}
    ${filename}=    Evaluate    'autotest-' + uuid.uuid4().hex + '.txt'    modules=uuid
    ${path}=    Join Path    ${OUTPUT DIR}    ${filename}
    Create File    ${path}    original
    ${pid}=    Launch Application With Args    ${EXE}    -multiInst -nosession -noPlugin "${path}"
    TRY
        Wait Until Element Exist    ${WINDOW}    retry=30x    retry_interval=500ms
        Wait Until Keyword Succeeds    10s    250ms    Name Contains Text    ${filename}    ${WINDOW}
        Press Key    s'CTRL+A'    ${WINDOW}
        Press Key    t'${EXPECTED}'
        Press Key    s'CTRL+S'
        Wait Until Keyword Succeeds    5s    200ms    Verify Saved Text    ${path}
        Take Screenshot    ${WINDOW}
        ${saved}=    Get File    ${path}    encoding=UTF-8-SIG
        Should Be Equal    ${saved}    intentional-mismatch
    FINALLY
        Close Application    ${pid}
    END

*** Keywords ***
Verify Saved Text
    [Arguments]    ${path}
    ${actual}=    Get File    ${path}    encoding=UTF-8-SIG
    Should Be Equal    ${actual}    ${EXPECTED}
