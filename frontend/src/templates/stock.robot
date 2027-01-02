*** Settings ***
Resource    ${CURDIR}/../libs/Acceptance.resource

*** Variables ***
${BASE_URL}    ${EMPTY}
${SKU}    ${EMPTY}

*** Test Cases ***
零售庫存一致性驗收
    [Tags]    acceptance    stock
    Should Not Be Empty    ${BASE_URL}    請設定 BASE_URL
    Should Not Be Empty    ${SKU}    請設定 SKU
    Check API Against Database    ${BASE_URL}/inventory/${SKU}    quantity    SELECT quantity FROM inventory WHERE sku = ?    ${SKU}
