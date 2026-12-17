import { expect, test, type Locator, type Page } from '@playwright/test'

// Phase 2 gate: a card can be created, edited and dragged end to end.
// Phase 3: the countdown starts in Working, and moving into Risk asks for a reason.

const cell = (page: Page, name: string) => page.getByRole('gridcell', { name, exact: true })

async function drag(page: Page, from: Locator, to: Locator) {
  const start = (await from.boundingBox())!
  const end = (await to.boundingBox())!
  await page.mouse.move(start.x + start.width / 2, start.y + 10)
  await page.mouse.down()
  // Move in steps: dnd-kit starts a drag only after the pointer travels a few pixels.
  await page.mouse.move(start.x + start.width / 2 + 10, start.y + 20, { steps: 5 })
  await page.mouse.move(end.x + end.width / 2, end.y + end.height / 2, { steps: 15 })
  await page.mouse.up()
}

test('create, edit, drag and move a card', async ({ page, request }) => {
  const title = `E2E card ${Date.now()}`
  await page.goto('/')
  await page.getByLabel('Your name').fill('Playwright')

  // Create
  await page.getByRole('button', { name: '+ Card' }).click()
  await page.getByLabel('New card title').fill(title)
  await page.getByRole('button', { name: 'Add', exact: true }).click()

  // Edit in the detail panel
  const panel = page.getByRole('complementary', { name: 'Card detail' })
  await expect(panel.getByLabel('Title')).toHaveValue(title)
  await panel.getByLabel('Hero').fill('Enoch')
  await panel.getByLabel('Why').fill('Prove the board works')
  await panel.getByLabel('When (days)').fill('3')
  await panel.getByRole('button', { name: 'Save' }).click()
  await expect(panel.getByRole('button', { name: 'Save' })).toBeDisabled()
  await panel.getByLabel('New note').fill('Started from Playwright')
  await panel.getByRole('button', { name: 'Add note' }).click()
  await expect(panel.getByText('Started from Playwright')).toBeVisible()
  await panel.getByRole('button', { name: 'Close card' }).click()

  const created = page.locator('article.card[data-card-key]', { hasText: title })
  await expect(created).toContainText('Enoch')
  const key = (await created.getAttribute('data-card-key'))!
  // The drag overlay is a copy of the card without data-card-key, so this finds the real one.
  const card = page.locator(`article.card[data-card-key="${key}"]`)

  // Drag from Planning to Working
  await drag(page, card, cell(page, 'Working, On Track'))
  await expect(cell(page, 'Working, On Track').locator(card)).toBeVisible()
  await expect(card).toContainText('3 days left')

  // Drag into the Risk lane: a reason is required, and Cancel cancels the move.
  await drag(page, card, cell(page, 'Working, Risk'))
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(cell(page, 'Working, On Track').locator(card)).toBeVisible()
  await drag(page, card, cell(page, 'Working, Risk'))
  await dialog.getByLabel('Why is it at risk?').fill('Waiting on review')
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(cell(page, 'Working, Risk').locator(`[data-card-key="${key}"]`)).toBeVisible()

  // Move to menu
  await card.getByLabel(`Move ${key} to`).selectOption({ label: 'Reviewing · On Track' })
  await expect(cell(page, 'Reviewing, On Track').locator(`[data-card-key="${key}"]`)).toBeVisible()

  // The server agrees, after a reload too.
  await page.reload()
  await expect(cell(page, 'Reviewing, On Track').locator(`[data-card-key="${key}"]`)).toBeVisible()

  await card.getByRole('button', { name: title }).click()
  await expect(panel.getByLabel('Hero')).toHaveValue('Enoch')
  const history = panel.getByRole('region', { name: 'Move history' })
  await expect(history.getByRole('listitem')).toHaveCount(3)
  await expect(history).toContainText('Playwright')
  const risks = panel.getByRole('region', { name: 'Risk history' })
  await expect(risks).toContainText('Waiting on review')
  await expect(panel.getByRole('region', { name: 'Timeline' })).toContainText('resolved in')

  // Clean up so the test can run again on the same database.
  const id = (await request.get('/api/board').then((r) => r.json())).columns
    .flatMap((c: { lanes: Record<string, { id: string; key: string }[]> }) =>
      Object.values(c.lanes).flat(),
    )
    .find((c: { key: string }) => c.key === key).id
  expect((await request.delete(`/api/cards/${id}`)).status()).toBe(204)
})
