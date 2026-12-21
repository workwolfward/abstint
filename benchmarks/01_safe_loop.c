// 区间分析可证：循环体内 i ∈ [0, 9]，a[i] 安全。
int main() {
  int a[10];
  int i;
  i = 0;
  while (i < 10) {
    a[i] = i;      //@ expect: safe
    i = i + 1;
  }
  return 0;
}
