/* Smallest G474 check for Renode: turn on USART2 and print one line, then stop. */
#include <stdint.h>

#define USART2_BASE 0x40004400u
#define RCC_APB1ENR1 (*(volatile uint32_t *)0x40021058u)
#define USART_CR1 (*(volatile uint32_t *)(USART2_BASE + 0x00u))
#define USART_ISR (*(volatile uint32_t *)(USART2_BASE + 0x1Cu))
#define USART_TDR (*(volatile uint32_t *)(USART2_BASE + 0x28u))
#define ISR_TXE (1u << 7)

extern uint32_t _stack_top;
void reset_handler(void);

__attribute__((section(".vectors"), used))
static const void *const vectors[2] = {&_stack_top, (const void *)reset_handler};

static void put(const char *s) {
    for (; *s != '\0'; ++s) {
        while ((USART_ISR & ISR_TXE) == 0u) {
        }
        USART_TDR = (uint32_t)(uint8_t)*s;
    }
}

void reset_handler(void) {
    RCC_APB1ENR1 |= 1u << 17; /* USART2 clock on */
    USART_CR1 = (1u << 0) | (1u << 3); /* UE and TE */
    put("c5t stm32g474 ok\n");
    for (;;) {
    }
}
