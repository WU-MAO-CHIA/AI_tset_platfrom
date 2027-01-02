*** Settings ***
Documentation    使用 Runner 內的獨立示範網頁、HTTP API 與唯讀 SQLite 比對訂單金額。
Library    Browser
Library    /run/autotest/OrderDemo.py
Resource    ${CURDIR}/../libs/CrossSystem.resource
Test Teardown    Close Browser
Suite Teardown    Stop Order Demo

*** Test Cases ***
訂單 0007 的網頁、API 與資料庫金額應相同
    [Tags]    Web    API    SQL    smoke
    ${page_url}    ${api_url}=    Start Order Demo
    New Browser    chromium    headless=True
    New Context
    New Page    ${page_url}
    ${id}=    Get Text    css=#order-id
    ${web}=    Get Text    css=#amount
    Should Be Equal As Strings    ${id}    0007
    Take Screenshot    filename=order-0007
    ${api}=    Get API Field    ${api_url}/orders/${id}    amount
    ${db}=    Query Test Value    SELECT amount FROM orders WHERE id = ?    ${id}
    ${amounts}=    Set Variable    訂單 ${id} · Web=${web} · API=${api} · SQL=${db}
    Log    ${amounts}
    Set Test Documentation    ${amounts}
    Set Suite Documentation    ${amounts}    append=True
    Check Cross System Value    ${web}    ${api}    ${db}
