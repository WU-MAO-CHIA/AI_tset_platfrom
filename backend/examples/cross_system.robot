*** Settings ***
Library    Browser
Resource    ${CURDIR}/../libs/CrossSystem.resource
Test Teardown    Close Browser

*** Variables ***
${BASE_URL}    ${EMPTY}
${CHROMIUM}    ${None}

*** Test Cases ***
訂單金額跨系統比對
    [Documentation]    以頁面上的訂單編號查詢 API 與 SQLite，比對同一筆訂單的金額。
    [Tags]    cross-system
    Should Not Be Empty    ${BASE_URL}
    New Browser    chromium    headless=True    executablePath=${CHROMIUM}
    New Context
    New Page    ${BASE_URL}
    ${id}=    Get Text    css=#order-id
    ${web}=    Get Text    css=#amount
    ${api}=    Get API Field    ${BASE_URL}/orders/${id}    amount
    ${db}=    Query Test Value    SELECT amount FROM orders WHERE id = ?    ${id}
    Check Cross System Value    ${web}    ${api}    ${db}
