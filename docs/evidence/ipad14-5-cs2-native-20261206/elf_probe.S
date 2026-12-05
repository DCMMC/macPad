    .text
    .globl _start
    .type _start,@function
_start:
    mov $0x46, %eax
    xor %ecx, %ecx
1:
    imul $33, %eax, %eax
    add %ecx, %eax
    and $0xffff, %eax
    inc %ecx
    cmp $2048, %ecx
    jne 1b
    cmp $0xfc46, %eax
    jne 2f
    mov $1, %eax
    cpuid
    bt $20, %ecx
    jnc 2f
    mov $-1, %eax
    mov $0x34333231, %ecx
    crc32 %ecx, %eax
    cmp $0x09c50b11, %eax
    jne 2f
    mov $1, %eax
    mov $1, %edi
    lea message(%rip), %rsi
    mov $message_size, %edx
    syscall
    mov $42, %edi
    jmp 3f
2:
    mov $3, %edi
3:
    mov $60, %eax
    syscall
    .section .rodata
message:
    .ascii "macws x86-64 ELF arithmetic, SSE4.2 CRC, and Linux write passed\n"
    .set message_size, . - message
