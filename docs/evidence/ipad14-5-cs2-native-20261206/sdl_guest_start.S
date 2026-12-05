.text
.globl _start
.type _start,@function
_start:
    movq (%rsp),%rdi
    leaq 8(%rsp),%rsi
    andq $-16,%rsp
    call run
    movl %eax,%edi
    movl $60,%eax
    syscall
