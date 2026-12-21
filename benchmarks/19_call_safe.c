// 被调函数内部自带循环：i ∈ [0, 9]，a[i] 安全。调用被内联后照常分析。
int fill() {
  int a[10];
  int i;
  i = 0;
  while (i < 10) {
    a[i] = i;      //@ expect: safe
    i = i + 1;
  }
  return 0;
}

int main() {
  return fill();
}
